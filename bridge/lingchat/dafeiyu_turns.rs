use std::time::Duration;

use axum::extract::{Path, Query, State};
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use axum::Json;
use sea_orm::{ConnectionTrait, DbBackend, Statement};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use tauri::{AppHandle, Emitter, Manager};
use tokio::sync::{Mutex, Notify};

use crate::ai_service::llm::slot_snapshot;
use crate::ai_service::message_system::generator::{GeneratorDeps, GeneratorSource, MessageGenerator};
use crate::ai_service::message_system::responses::event_names;
use crate::dafeiyu_bridge::{failure, model_configured, Presentation};
use crate::db::managers::save_repo::SaveRepo;
use crate::AppState;

#[derive(Default)]
pub struct Turns {
    active: Mutex<Option<Turn>>,
    settled: Notify,
}

#[derive(Clone, PartialEq, Eq, Deserialize, Serialize)]
pub struct TurnRequest {
    turn_id: String,
    text: Option<String>,
    instruction: Option<String>,
    #[serde(default)]
    background: bool,
    #[serde(skip_serializing, default)]
    retry: bool,
}

#[derive(Clone, Deserialize, Serialize)]
struct Sentence {
    index: usize,
    text: String,
    emotion: String,
    voice: String,
}

#[derive(Clone, Deserialize, Serialize)]
struct Turn {
    request: TurnRequest,
    state: String,
    presentation: String,
    lines: Vec<Sentence>,
    error: Option<String>,
    result: Option<String>,
    next_line: usize,
}

impl Turn {
    fn snapshot(&self, after: i64) -> Response {
        let lines: Vec<_> = self.lines.iter().filter(|line| line.index as i64 > after).collect();
        Json(json!({
            "bridge": "dafeiyu-lingchat", "version": 1, "turn_id": self.request.turn_id,
            "state": self.state, "presentation": self.presentation, "lines": lines,
            "error": self.error, "result": self.result,
        })).into_response()
    }

    fn in_progress(&self) -> bool {
        self.state == "running" || self.presentation == "pending"
    }
}

#[derive(Deserialize)]
pub struct Cursor { after: Option<i64> }

fn turn_error(code: StatusCode, kind: &str, message: &str) -> Response {
    (code, Json(json!({
        "bridge": "dafeiyu-lingchat", "version": 1, "code": kind, "error": message,
    }))).into_response()
}

pub async fn initialize(state: &AppState) -> anyhow::Result<()> {
    state.db.execute_unprepared(
        "CREATE TABLE IF NOT EXISTS dafeiyu_turn (id TEXT PRIMARY KEY, receipt TEXT NOT NULL)"
    ).await?;
    Ok(())
}

async fn receipt(app: &AppHandle, id: &str) -> anyhow::Result<Option<Turn>> {
    let row = app.state::<AppState>().db.query_one(Statement::from_sql_and_values(
        DbBackend::Sqlite, "SELECT receipt FROM dafeiyu_turn WHERE id = ?", [id.into()],
    )).await?;
    row.map(|row| {
        let encoded: String = row.try_get("", "receipt")?;
        Ok(serde_json::from_str(&encoded)?)
    }).transpose()
}

async fn persist<C: ConnectionTrait>(db: &C, turn: &Turn) -> anyhow::Result<()> {
    write_receipt(db, &turn.request.turn_id, &serde_json::to_string(turn)?).await
}

pub async fn write_receipt<C: ConnectionTrait>(db: &C, id: &str, encoded: &str) -> anyhow::Result<()> {
    db.execute(Statement::from_sql_and_values(
        DbBackend::Sqlite,
        "INSERT INTO dafeiyu_turn (id, receipt) VALUES (?, ?) ON CONFLICT (id) DO UPDATE SET receipt = excluded.receipt",
        [id.into(), encoded.into()],
    )).await?;
    Ok(())
}

pub async fn get_turn(
    State(app): State<AppHandle>, Path(id): Path<String>, Query(cursor): Query<Cursor>,
) -> Response {
    let after = cursor.after.unwrap_or(-1);
    let turns = app.state::<Turns>();
    let active = turns.active.lock().await;
    if let Some(turn) = active.as_ref().filter(|turn| turn.request.turn_id == id) {
        return turn.snapshot(after);
    }
    match receipt(&app, &id).await {
        Ok(Some(turn)) => turn.snapshot(after),
        Ok(None) => turn_error(StatusCode::NOT_FOUND, "unknown_turn", "找不到这次对话。"),
        Err(error) => storage_failure(error),
    }
}

fn storage_failure(error: anyhow::Error) -> Response {
    tracing::error!("Dafeiyu turn receipt: {error:#}");
    turn_error(StatusCode::INTERNAL_SERVER_ERROR, "storage", "无法读取或保存大肥鱼的对话。")
}

pub async fn start_turn(State(app): State<AppHandle>, Json(mut request): Json<TurnRequest>) -> Response {
    request.text = request.text.take().map(|s| s.trim().to_owned()).filter(|s| !s.is_empty());
    request.instruction = request.instruction.take().map(|s| s.trim().to_owned()).filter(|s| !s.is_empty());
    if request.turn_id.is_empty() || request.turn_id.len() > 80
        || !request.turn_id.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-' || c == b'_')
        || request.text.as_ref().is_some_and(|s| s.chars().count() > 8_000)
        || request.instruction.as_ref().is_some_and(|s| s.chars().count() > 24_000)
        || (request.text.is_none() && request.instruction.is_none())
        || (request.background && (request.instruction.is_none() || request.text.is_some()))
    {
        return turn_error(StatusCode::BAD_REQUEST, "invalid_turn", "对话内容或编号无效。");
    }

    let retry = std::mem::take(&mut request.retry);
    let turns = app.state::<Turns>();
    let mut active = turns.active.lock().await;
    let existing = if let Some(turn) = active.as_ref().filter(|turn| turn.request.turn_id == request.turn_id) {
        Some(turn.clone())
    } else {
        match receipt(&app, &request.turn_id).await {
            Ok(previous) => previous,
            Err(error) => return storage_failure(error),
        }
    };
    if let Some(previous) = existing {
        if previous.request != request {
            return turn_error(StatusCode::CONFLICT, "turn_conflict", "编号已用于另一条对话。");
        }
        if previous.state != "failed" || !retry {
            return previous.snapshot(-1);
        }
    }
    if active.as_ref().is_some_and(Turn::in_progress) {
        return turn_error(StatusCode::CONFLICT, "busy", "大肥鱼正在处理另一条消息，请稍后重试。");
    }
    if !app.state::<Presentation>().is_ready().await {
        return failure(StatusCode::SERVICE_UNAVAILABLE, "大肥鱼还未准备好。");
    }
    if !model_configured(&app).await {
        return turn_error(StatusCode::SERVICE_UNAVAILABLE, "model_unconfigured", "请在 LingChat 设置中配置 DeepSeek。");
    }

    let turn = Turn {
        request, state: "running".into(), presentation: "pending".into(),
        lines: Vec::new(), error: None, result: None, next_line: 0,
    };
    let response = turn.snapshot(-1);
    *active = Some(turn.clone());
    tokio::spawn(run_turn(app.clone(), turn));
    response
}

async fn run_turn(app: AppHandle, mut turn: Turn) {
    let state = app.state::<AppState>();
    let _lock = state.generation_lock.lock().await;
    let turns = app.state::<Turns>();
    let outcome = generate(&app, &state, &mut turn).await;
    match outcome {
        Ok(replies) => {
            *turns.active.lock().await = Some(turn.clone());
            if turn.request.background { return; }
            for (index, mut reply) in replies.into_iter().enumerate() {
                reply["bridgeLine"] = json!({"turnId": turn.request.turn_id, "index": index});
                if app.emit(event_names::AI_REPLY, &reply).is_err() {
                    break;
                }
            }
            let completed = tokio::time::timeout(Duration::from_secs(240), async {
                loop {
                    let notified = turns.settled.notified();
                    if !turns.active.lock().await.as_ref().is_some_and(|active| {
                        active.request.turn_id == turn.request.turn_id && active.in_progress()
                    }) {
                        break;
                    }
                    notified.await;
                }
            }).await;
            if completed.is_err() {
                let mut active = turns.active.lock().await;
                if let Some(turn) = active.as_mut().filter(|active| {
                    active.request.turn_id == turn.request.turn_id && active.presentation == "pending"
                }) {
                    turn.presentation = "failed".into();
                    if let Err(error) = persist(&state.db, turn).await { tracing::error!("{error:#}"); }
                    let _ = app.emit(event_names::STATUS_RESET, json!({"status": "input"}));
                }
            }
        }
        Err(error) => {
            tracing::warn!("Dafeiyu generation failed: {error:#}");
            turn.state = "failed".into();
            turn.presentation = "skipped".into();
            turn.lines.clear();
            turn.result = None;
            turn.error = Some("大肥鱼未能回复。请检查 DeepSeek 设置或网络后重试。".into());
            if let Err(error) = persist(&state.db, &turn).await { tracing::error!("{error:#}"); }
            *turns.active.lock().await = Some(turn);
        }
    }
}

async fn generate(app: &AppHandle, state: &AppState, turn: &mut Turn) -> anyhow::Result<Vec<Value>> {
    let llm = slot_snapshot(&state.chat.llm).await.ok_or_else(|| anyhow::anyhow!("missing DeepSeek"))?;
    let game = state.ai_service.lock().await.game_status.clone();
    let (generation, save_id, original_len) = {
        let game = game.lock().await;
        (game.preview_generation, game.active_save_id, game.line_list.len())
    };
    let generator = MessageGenerator::new(GeneratorDeps {
        source: GeneratorSource::UserChat, app: app.clone(), db: state.db.clone(),
        game_status: game.clone(), processor: state.chat.processor.clone(), translator: state.chat.translator.clone(),
        llm, tool_registry: state.tool_registry.clone(), concurrency: 1, god_agent: None,
        suppress_thinking: true, generation, is_preview: false, transient_image: None,
    });
    if turn.request.background {
        turn.result = Some(generator.bridge_background(turn.request.instruction.as_deref().unwrap_or_default()).await?);
        turn.state = "complete".into();
        turn.presentation = "skipped".into();
        persist(&state.db, turn).await?;
        return Ok(Vec::new());
    }

    let outcome = async {
        let (result, replies) = generator.bridge_message(
            turn.request.text.as_deref(), turn.request.instruction.as_deref(),
        ).await?;
        turn.result = Some(result);
        turn.state = "complete".into();
        turn.lines = replies.iter().enumerate().map(|(index, reply)| Sentence {
            index, text: reply.message.clone(), emotion: reply.emotion.clone(),
            voice: if reply.audio_file.is_some() { "pending" } else { "unavailable" }.into(),
        }).collect();

        // Commit the completed receipt and its native lines together. If the app
        // closes during playback, a reconnect can still recover the generated text.
        let mut recovered = turn.clone();
        recovered.presentation = "failed".into();
        for line in &mut recovered.lines {
            if line.voice == "pending" { line.voice = "unavailable".into(); }
        }
        let save_id = save_id.ok_or_else(|| anyhow::anyhow!("missing dedicated save"))?;
        let lines = game.lock().await.line_list.clone();
        SaveRepo::sync_bridge_lines(&state.db, save_id, &lines, &turn.request.turn_id, &serde_json::to_string(&recovered)?).await?;
        Ok(replies.into_iter().map(|reply| json!(reply)).collect())
    }.await;
    if outcome.is_err() {
        let mut game = game.lock().await;
        game.line_list.truncate(original_len);
        game.role_manager.invalidate_memory_history();
        if let Err(error) = game.refresh_memories(&state.db).await { tracing::error!("{error:#}"); }
    }
    outcome
}

#[tauri::command]
pub async fn bridge_line_state(app: AppHandle, turn_id: String, index: usize, state: String) {
    let turns = app.state::<Turns>();
    let mut active = turns.active.lock().await;
    let Some(turn) = active.as_mut().filter(|turn| {
        turn.request.turn_id == turn_id && turn.presentation == "pending" && turn.next_line == index
    }) else { return; };
    let Some(line) = turn.lines.get_mut(index) else { return; };
    match state.as_str() {
        "playing" if line.voice == "pending" => line.voice = state,
        "played" | "unavailable" if line.voice == "pending" || line.voice == "playing" => line.voice = state,
        "finished" => {
            if line.voice == "pending" || line.voice == "playing" { line.voice = "unavailable".into(); }
            turn.next_line += 1;
            if turn.next_line == turn.lines.len() {
                turn.presentation = "complete".into();
                if let Err(error) = persist(&app.state::<AppState>().db, turn).await { tracing::error!("{error:#}"); }
                turns.settled.notify_one();
            }
        }
        _ => {}
    }
}
