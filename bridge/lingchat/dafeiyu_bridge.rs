use std::fs::{self, File, OpenOptions};
use std::time::Duration;

use axum::extract::{Request, State};
use axum::http::{StatusCode, header};
use axum::middleware::{self, Next};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use serde::Deserialize;
use serde_json::{Value, json};
use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindowBuilder};
use tokio::sync::Mutex;

use crate::AppState;
use crate::ai_service::llm::{provider_config::resolve_chat_provider, slot_snapshot};
use crate::api::{game, save};
use crate::db::managers::{role_repo::RoleRepo, save_repo::SaveRepo};

pub const SAVE_TITLE: &str = "大肥鱼学习桌宠专用会话";

#[derive(Default)]
pub struct Presentation {
    ready: Mutex<Option<Result<(), String>>>,
}

impl Presentation {
    pub async fn is_ready(&self) -> bool {
        self.ready.lock().await.as_ref().is_some_and(Result::is_ok)
    }
}

pub fn lock_profile(app: &AppHandle) -> anyhow::Result<File> {
    let folder = app.path().app_local_data_dir()?;
    fs::create_dir_all(&folder)?;
    let lock = OpenOptions::new()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(folder.join("bridge.lock"))?;
    lock.try_lock()?;
    Ok(lock)
}

pub async fn serve(app: AppHandle) -> anyhow::Result<()> {
    crate::dafeiyu_turns::initialize(&app.state::<AppState>()).await?;
    let listener = tokio::net::TcpListener::bind((std::net::Ipv4Addr::LOCALHOST, 0)).await?;
    let port = listener.local_addr()?.port();
    let token = uuid::Uuid::new_v4().simple().to_string();
    let api = Router::new()
        .route("/v1/status", get(status))
        .route("/v1/character", post(character))
        .route("/v1/settings", post(settings))
        .route("/v1/turns", post(crate::dafeiyu_turns::start_turn))
        .route("/v1/turns/:id", get(crate::dafeiyu_turns::get_turn))
        .route_layer(middleware::from_fn_with_state(format!("Bearer {token}"), authorize))
        .with_state(app.clone());

    let folder = app.path().app_local_data_dir()?;
    let pending = folder.join("bridge.json.tmp");
    fs::write(&pending, serde_json::to_vec(&json!({"version": 1, "port": port, "token": token}))?)?;
    fs::rename(pending, folder.join("bridge.json"))?;
    axum::serve(listener, api).await?;
    Ok(())
}

async fn authorize(State(token): State<String>, request: Request, next: Next) -> Response {
    let supplied = request.headers().get(header::AUTHORIZATION).and_then(|v| v.to_str().ok());
    if supplied != Some(token.as_str()) {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    next.run(request).await
}

#[tauri::command]
pub async fn bridge_load_session(app: AppHandle) -> Result<game::WebInitData, String> {
    // A locally bundled webview can load before the application state is filled.
    let started = tokio::time::Instant::now();
    let state = loop {
        if let Some(state) = app.try_state::<AppState>() {
            if state.inner.get().is_some() {
                break state;
            }
        }
        if started.elapsed() >= Duration::from_secs(30) {
            return Err("LingChat 初始化超时。".into());
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    };

    let role = RoleRepo::get_all_main_roles(&state.db)
        .await
        .map_err(|err| err.to_string())?
        .into_iter()
        .find(|role| role.resource_folder.as_deref() == Some("DeepSeek"))
        .ok_or("缺少 LingChat 的 DeepSeek 角色资源。")?;

    let previous = SaveRepo::find_save_by_title_prefix(&state.db, SAVE_TITLE)
        .await
        .map_err(|err| err.to_string())?;
    if let Some(previous) = previous {
        if previous.main_role_id != Some(role.id) {
            return Err("桌宠专用会话的角色无法验证。".into());
        }
        return save::load_save(app.clone(), previous.id).await;
    }

    let init = game::select_character(app.clone(), role.id).await?;
    save::create_save(app.clone(), SAVE_TITLE.to_owned(), None).await?;
    Ok(init)
}

#[tauri::command]
pub async fn bridge_pet_ready(app: AppHandle, error: Option<String>) {
    if let Some(error) = &error {
        tracing::error!("Dafeiyu pet initialization failed: {error}");
    }
    *app.state::<Presentation>().ready.lock().await = Some(
        error.map_or(Ok(()), |_| Err("大肥鱼未能加载。请检查桥接版的 DeepSeek 角色资源。".into())),
    );
}

#[tauri::command]
pub async fn bridge_open_settings(app: AppHandle) -> Result<(), String> {
    if let Some(window) = app.get_webview_window("settings") {
        window.unminimize().map_err(|err| err.to_string())?;
        return window.set_focus().map_err(|err| err.to_string());
    }
    WebviewWindowBuilder::new(&app, "settings", WebviewUrl::App("bridge-settings".into()))
        .title("LingChat 桥接版设置")
        .inner_size(950.0, 720.0)
        .build()
        .map_err(|err| err.to_string())?;
    Ok(())
}


#[tauri::command]
pub fn bridge_hide_character(app: AppHandle) -> Result<(), String> {
    let window = app.get_webview_window("main").ok_or("找不到大肥鱼的角色窗。")?;
    hide(&window)
}

#[tauri::command]
pub fn bridge_close(app: AppHandle) -> Result<(), String> {
    app.get_webview_window("main")
        .ok_or_else(|| "找不到大肥鱼的角色窗。".to_string())?
        .close()
        .map_err(|err| err.to_string())
}

#[derive(Clone, Copy, Deserialize)]
struct CalendarRect {
    left: i32,
    top: i32,
    right: i32,
    bottom: i32,
}

#[derive(Deserialize)]
struct CharacterRequest {
    visible: Option<bool>,
    calendar: Option<CalendarRect>,
}

pub async fn model_configured(app: &AppHandle) -> bool {
    let state = app.state::<AppState>();
    resolve_chat_provider(app).is_some_and(|provider| {
        provider.provider == "deepseek" && !provider.api_key.trim().is_empty()
    }) && slot_snapshot(&state.chat.llm).await.is_some()
}

async fn status(State(app): State<AppHandle>) -> Json<Value> {
    let model_configured = model_configured(&app).await;
    let ready = app.state::<Presentation>().is_ready().await;
    let visible = app.get_webview_window("main").is_some_and(|window| window.is_visible().unwrap_or(false));
    Json(json!({
        "bridge": "dafeiyu-lingchat",
        "version": 1,
        "model_configured": model_configured,
        "character_ready": ready,
        "character_visible": visible
    }))
}

pub fn failure(code: StatusCode, error: &str) -> Response {
    (code, Json(json!({"bridge": "dafeiyu-lingchat", "version": 1, "error": error}))).into_response()
}

async fn settings(State(app): State<AppHandle>) -> Response {
    if let Err(error) = bridge_open_settings(app.clone()).await {
        tracing::warn!("Dafeiyu settings: {error}");
        return failure(StatusCode::INTERNAL_SERVER_ERROR, "无法打开 LingChat 设置。");
    }
    status(State(app)).await.into_response()
}

async fn character(State(app): State<AppHandle>, Json(request): Json<CharacterRequest>) -> Response {
    let Some(window) = app.get_webview_window("main") else {
        return failure(StatusCode::SERVICE_UNAVAILABLE, "找不到大肥鱼的角色窗。");
    };
    if request.visible == Some(true) {
        let presentation = app.state::<Presentation>();
        let ready = presentation.ready.lock().await;
        match ready.as_ref() {
            Some(Ok(())) => {}
            Some(Err(error)) => return failure(StatusCode::SERVICE_UNAVAILABLE, error),
            None => return (StatusCode::SERVICE_UNAVAILABLE, Json(json!({
                "bridge": "dafeiyu-lingchat",
                "version": 1,
                "starting": true,
                "error": "大肥鱼正在准备，请稍后重试。"
            }))).into_response(),
        }
    }

    let operation = if request.visible == Some(false) {
        hide(&window)
    } else if let Some(rect) = request.calendar {
        if rect.left >= rect.right || rect.top >= rect.bottom {
            return failure(StatusCode::BAD_REQUEST, "日历窗口位置无效。");
        }
        dock(&window, rect, request.visible == Some(true))
    } else if request.visible == Some(true) {
        return failure(StatusCode::BAD_REQUEST, "显示大肥鱼需要日历窗口位置。");
    } else {
        Ok(())
    };
    if let Err(error) = operation {
        tracing::warn!("Dafeiyu character window: {error}");
        return failure(StatusCode::INTERNAL_SERVER_ERROR, "无法调整大肥鱼的角色窗。");
    }
    status(State(app)).await.into_response()
}

#[cfg(target_os = "windows")]
fn dock(window: &tauri::WebviewWindow, rect: CalendarRect, show: bool) -> Result<(), String> {
    use windows::Win32::Foundation::HWND;
    use windows::Win32::UI::WindowsAndMessaging::{
        HWND_TOPMOST, SWP_NOACTIVATE, SWP_NOSIZE, SWP_SHOWWINDOW, SetWindowPos,
    };

    let x = (f64::from(rect.left) + f64::from(rect.right)) * 0.5;
    let y = (f64::from(rect.top) + f64::from(rect.bottom)) * 0.5;
    let monitor = window.monitor_from_point(x, y).map_err(|err| err.to_string())?
        .or_else(|| window.primary_monitor().ok().flatten())
        .ok_or("没有可用于停靠的显示器")?;
    let area = monitor.work_area();
    let size = window.outer_size().map_err(|err| err.to_string())?;
    let current_scale = window.scale_factor().map_err(|err| err.to_string())?;
    let ratio = monitor.scale_factor() / current_scale;
    let width = (f64::from(size.width) * ratio).round() as i64;
    let height = (f64::from(size.height) * ratio).round() as i64;
    let gap = (8.0 * monitor.scale_factor()).round() as i64;
    let left = i64::from(area.position.x);
    let top = i64::from(area.position.y);
    let right = left + i64::from(area.size.width);
    let bottom = top + i64::from(area.size.height);
    let right_of_calendar = i64::from(rect.right) + gap;
    let left_of_calendar = i64::from(rect.left) - width - gap;
    let preferred = if right_of_calendar + width <= right || left_of_calendar < left {
        right_of_calendar
    } else {
        left_of_calendar
    };
    let x = preferred.clamp(left, left.max(right - width)) as i32;
    let y = i64::from(rect.top).clamp(top, top.max(bottom - height)) as i32;
    let handle = window.hwnd().map_err(|err| err.to_string())?;
    let mut flags = SWP_NOACTIVATE | SWP_NOSIZE;
    if show {
        flags |= SWP_SHOWWINDOW;
    }
    unsafe { SetWindowPos(HWND(handle.0), Some(HWND_TOPMOST), x, y, 0, 0, flags) }
        .map_err(|err| err.to_string())
}

#[cfg(not(target_os = "windows"))]
fn dock(_: &tauri::WebviewWindow, _: CalendarRect, _: bool) -> Result<(), String> {
    Err("桥接版角色窗需要 Windows。".into())
}

#[cfg(target_os = "windows")]
fn hide(window: &tauri::WebviewWindow) -> Result<(), String> {
    use windows::Win32::Foundation::HWND;
    use windows::Win32::UI::WindowsAndMessaging::{
        SWP_HIDEWINDOW, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, SWP_NOZORDER, SetWindowPos,
    };

    let handle = window.hwnd().map_err(|error| error.to_string())?;
    unsafe {
        SetWindowPos(
            HWND(handle.0), None, 0, 0, 0, 0,
            SWP_HIDEWINDOW | SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER,
        )
    }.map_err(|error| error.to_string())
}

#[cfg(not(target_os = "windows"))]
fn hide(window: &tauri::WebviewWindow) -> Result<(), String> {
    window.hide().map_err(|error| error.to_string())
}
