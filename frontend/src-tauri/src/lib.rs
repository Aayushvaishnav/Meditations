use std::io::Write;
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde::Serialize;
use tauri::{
    menu::{Menu, MenuItem},
    tray::TrayIconBuilder,
    Emitter, Manager, RunEvent, State,
};
use tauri_plugin_global_shortcut::{Builder as ShortcutBuilder, ShortcutState};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

fn show_main(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

#[derive(Clone, Serialize)]
struct BackendConnectionInfo {
    port: Option<u16>,
    token: Option<String>,
    status: String,
    error: Option<String>,
    log_dir: Option<String>,
}

struct BackendInner {
    port: Option<u16>,
    token: Option<String>,
    status: String,
    error: Option<String>,
    log_dir: Option<String>,
    child: Option<CommandChild>,
    generation: u64,
    terminated: bool,
}

impl BackendInner {
    fn new(dev_mode: bool, log_dir: Option<String>) -> Self {
        Self {
            port: None,
            token: None,
            status: if dev_mode {
                "dev".to_string()
            } else {
                "stopped".to_string()
            },
            error: None,
            log_dir,
            child: None,
            generation: 0,
            terminated: false,
        }
    }

    fn snapshot(&self) -> BackendConnectionInfo {
        BackendConnectionInfo {
            port: self.port,
            token: self.token.clone(),
            status: self.status.clone(),
            error: self.error.clone(),
            log_dir: self.log_dir.clone(),
        }
    }
}

/// Runtime state of the managed sidecar backend.
struct BackendState {
    inner: Mutex<BackendInner>,
}

impl BackendState {
    fn new(dev_mode: bool, log_dir: Option<String>) -> Self {
        Self {
            inner: Mutex::new(BackendInner::new(dev_mode, log_dir)),
        }
    }

    fn snapshot(&self) -> BackendConnectionInfo {
        self.inner
            .lock()
            .map(|g| g.snapshot())
            .unwrap_or(BackendConnectionInfo {
                port: None,
                token: None,
                status: "stopped".to_string(),
                error: Some("Backend state lock poisoned".to_string()),
                log_dir: None,
            })
    }
}

fn generate_launch_token() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::getrandom(&mut bytes).map_err(|err| format!("failed to generate API token: {err}"))?;
    let mut out = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        use std::fmt::Write as _;
        let _ = write!(&mut out, "{b:02x}");
    }
    Ok(out)
}

fn sidecar_binary_path(resource_dir: &Path) -> PathBuf {
    #[cfg(windows)]
    let binary_name = "meditations-backend.exe";
    #[cfg(not(windows))]
    let binary_name = "meditations-backend";
    resource_dir
        .join("binaries")
        .join("meditations-backend")
        .join(binary_name)
}

#[tauri::command]
fn backend_port(state: State<'_, BackendState>) -> Option<u16> {
    state.inner.lock().ok().and_then(|guard| guard.port)
}

#[tauri::command]
fn backend_connection(state: State<'_, BackendState>) -> BackendConnectionInfo {
    state.snapshot()
}

#[tauri::command]
fn restart_backend(app: tauri::AppHandle) -> BackendConnectionInfo {
    if cfg!(dev) {
        return app
            .try_state::<BackendState>()
            .map(|s| s.snapshot())
            .unwrap_or(BackendConnectionInfo {
                port: None,
                token: None,
                status: "dev".to_string(),
                error: None,
                log_dir: None,
            });
    }
    graceful_stop_backend(&app);
    start_managed_backend(&app)
}

fn build_shutdown_request(port: u16, token: Option<&str>) -> String {
    let auth_header = match token {
        Some(tok) if !tok.is_empty() => format!("Authorization: Bearer {tok}\r\n"),
        _ => String::new(),
    };
    format!(
        "POST /api/internal/shutdown HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{auth_header}Content-Length: 0\r\nConnection: close\r\n\r\n"
    )
}

fn request_graceful_http_shutdown(port: u16, token: Option<&str>) {
    if let Ok(mut stream) = TcpStream::connect_timeout(
        &std::net::SocketAddr::from(([127, 0, 0, 1], port)),
        Duration::from_millis(500),
    ) {
        let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
        let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
        let req = build_shutdown_request(port, token);
        let _ = stream.write_all(req.as_bytes());
        let _ = stream.flush();
    }
}

fn graceful_stop_backend(app: &tauri::AppHandle) {
    let Some(state) = app.try_state::<BackendState>() else {
        return;
    };
    let (port, token, child) = {
        let Ok(mut guard) = state.inner.lock() else {
            return;
        };
        let port = guard.port.take();
        let token = guard.token.take();
        let child = guard.child.take();
        guard.status = "stopped".to_string();
        (port, token, child)
    };

    if let Some(port) = port {
        request_graceful_http_shutdown(port, token.as_deref());
        let deadline = Instant::now() + Duration::from_secs(4);
        while Instant::now() < deadline {
            let still_open = TcpStream::connect_timeout(
                &std::net::SocketAddr::from(([127, 0, 0, 1], port)),
                Duration::from_millis(100),
            )
            .is_ok();
            if !still_open {
                // Give uvicorn a brief moment to finish lifespan cleanup/WAL checkpoint
                std::thread::sleep(Duration::from_millis(150));
                return;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
    }

    if let Some(child) = child {
        log::warn!("sidecar did not exit within graceful shutdown window; killing");
        let _ = child.kill();
    }
}

fn wait_for_port_while_alive(
    app: &tauri::AppHandle,
    generation: u64,
    port: u16,
    timeout: Duration,
) -> Result<(), String> {
    let start = Instant::now();
    while start.elapsed() < timeout {
        if let Some(state) = app.try_state::<BackendState>() {
            if let Ok(guard) = state.inner.lock() {
                if guard.generation == generation && guard.terminated {
                    return Err(guard
                        .error
                        .clone()
                        .unwrap_or_else(|| "Backend exited during startup".to_string()));
                }
            }
        }
        if TcpStream::connect(("127.0.0.1", port)).is_ok() {
            return Ok(());
        }
        std::thread::sleep(Duration::from_millis(150));
    }
    Err(format!("Backend not reachable on 127.0.0.1:{port} after {}s", timeout.as_secs()))
}

fn emit_backend_status(app: &tauri::AppHandle, info: &BackendConnectionInfo) {
    let _ = app.emit("backend-status", info.clone());
}

fn maybe_import_legacy_db(legacy: &Path, db_path: &Path) -> Result<bool, String> {
    if db_path.exists() {
        return Ok(false);
    }
    let wal = PathBuf::from(format!("{}-wal", legacy.display()));
    let shm = PathBuf::from(format!("{}-shm", legacy.display()));
    if wal.exists() || shm.exists() {
        return Err(format!(
            "legacy db {} has WAL sidecars — stop the dev backend so it checkpoints, then retry the import",
            legacy.display()
        ));
    }
    std::fs::copy(legacy, db_path)
        .map(|_| true)
        .map_err(|err| format!("legacy db import failed: {err}"))
}

fn spawn_backend(
    app: &tauri::AppHandle,
    port: u16,
    token: &str,
    generation: u64,
) -> Result<CommandChild, String> {
    let db_dir = app
        .path()
        .app_data_dir()
        .map_err(|err| format!("app data dir unavailable: {err}"))?;
    let _ = std::fs::create_dir_all(&db_dir);
    let db_path = db_dir.join("journal.db");

    // one-time, non-destructive import of a legacy dev database; skipped when
    // WAL sidecars exist (uncheckpointed writes + torn-copy risk)
    if let Ok(legacy) = std::env::var("MEDITATIONS_LEGACY_DB") {
        if let Err(err) = maybe_import_legacy_db(&PathBuf::from(legacy), &db_path) {
            log::warn!("{err}");
        }
    }

    // the sidecar is a bundled resource directory, NOT an externalBin sibling
    // of the executable — resolve it from the resource dir
    let bin = match app.path().resource_dir() {
        Ok(dir) => sidecar_binary_path(&dir),
        Err(err) => {
            return Err(format!("resource dir unavailable: {err}"));
        }
    };

    let result = tauri::async_runtime::block_on(async {
        app.shell()
            .command(&bin)
            .env("MEDITATIONS_PORT", port.to_string())
            .env("JOURNAL_DB_PATH", db_path.to_string_lossy().to_string())
            .env("JOURNAL_API_TOKEN", token)
            .env("JOURNAL_ALLOW_LOCALHOST_CORS", "false")
            .spawn()
    });
    match result {
        Ok((mut rx, child)) => {
            let handle = app.clone();
            // drain sidecar output into the log so its stdout pipe never
            // fills; watch for unexpected death and notify the WebView
            tauri::async_runtime::spawn(async move {
                while let Some(event) = rx.recv().await {
                    match event {
                        CommandEvent::Stdout(line) | CommandEvent::Stderr(line) => {
                            log::info!("[backend] {}", String::from_utf8_lossy(&line).trim_end());
                        }
                        CommandEvent::Error(err) => log::warn!("[backend] {err}"),
                        CommandEvent::Terminated(payload) => {
                            let reason = match (payload.code, payload.signal) {
                                (Some(code), _) => format!("Backend exited with code {code}"),
                                (None, Some(sig)) => format!("Backend terminated by signal {sig}"),
                                (None, None) => "Backend process stopped unexpectedly".to_string(),
                            };
                            log::warn!("[backend] {reason}; detaching port");
                            let snapshot = handle.try_state::<BackendState>().and_then(|state| {
                                let mut guard = state.inner.lock().ok()?;
                                if guard.generation != generation {
                                    return None;
                                }
                                guard.port = None;
                                guard.token = None;
                                guard.child = None;
                                guard.terminated = true;
                                guard.status = "stopped".to_string();
                                guard.error = Some(reason);
                                Some(guard.snapshot())
                            });
                            if let Some(info) = snapshot {
                                emit_backend_status(&handle, &info);
                            }
                        }
                        _ => {}
                    }
                }
            });
            Ok(child)
        }
        Err(err) => Err(format!("backend sidecar failed to spawn: {err}")),
    }
}

fn start_managed_backend(app: &tauri::AppHandle) -> BackendConnectionInfo {
    let port = match TcpListener::bind(("127.0.0.1", 0)).and_then(|l| l.local_addr()) {
        Ok(addr) => addr.port(),
        Err(err) => {
            let reason = format!("Failed to allocate loopback port: {err}");
            log::warn!("{reason}");
            return mark_backend_failed(app, reason);
        }
    };
    let token = match generate_launch_token() {
        Ok(tok) => tok,
        Err(reason) => {
            log::warn!("{reason}");
            return mark_backend_failed(app, reason);
        }
    };

    let generation = {
        let Some(state) = app.try_state::<BackendState>() else {
            return BackendConnectionInfo {
                port: None,
                token: None,
                status: "stopped".to_string(),
                error: Some("Backend state not initialized".to_string()),
                log_dir: None,
            };
        };
        let Ok(mut guard) = state.inner.lock() else {
            return state.snapshot();
        };
        guard.generation += 1;
        guard.terminated = false;
        guard.port = None;
        guard.token = None;
        guard.error = None;
        guard.status = "restarting".to_string();
        guard.generation
    };

    let child = match spawn_backend(app, port, &token, generation) {
        Ok(child) => child,
        Err(reason) => {
            log::warn!("{reason}");
            return mark_backend_failed(app, reason);
        }
    };

    if let Some(state) = app.try_state::<BackendState>() {
        if let Ok(mut guard) = state.inner.lock() {
            if guard.generation == generation && !guard.terminated {
                guard.child = Some(child);
            }
        }
    }

    match wait_for_port_while_alive(app, generation, port, Duration::from_secs(15)) {
        Ok(()) => {
            let snapshot = app
                .try_state::<BackendState>()
                .and_then(|state| {
                    let mut guard = state.inner.lock().ok()?;
                    if guard.generation != generation || guard.terminated {
                        return Some(guard.snapshot());
                    }
                    guard.port = Some(port);
                    guard.token = Some(token);
                    guard.status = "running".to_string();
                    guard.error = None;
                    Some(guard.snapshot())
                })
                .unwrap_or(BackendConnectionInfo {
                    port: None,
                    token: None,
                    status: "stopped".to_string(),
                    error: Some("Backend state unavailable".to_string()),
                    log_dir: None,
                });
            emit_backend_status(app, &snapshot);
            snapshot
        }
        Err(reason) => {
            log::warn!("{reason}");
            // Kill any hung child that never opened the port
            if let Some(state) = app.try_state::<BackendState>() {
                if let Ok(mut guard) = state.inner.lock() {
                    if guard.generation == generation {
                        if let Some(hung_child) = guard.child.take() {
                            let _ = hung_child.kill();
                        }
                    }
                }
            }
            mark_backend_failed(app, reason)
        }
    }
}

fn mark_backend_failed(app: &tauri::AppHandle, reason: String) -> BackendConnectionInfo {
    let snapshot = app
        .try_state::<BackendState>()
        .and_then(|state| {
            let mut guard = state.inner.lock().ok()?;
            guard.port = None;
            guard.token = None;
            guard.status = "stopped".to_string();
            guard.error = Some(reason.clone());
            Some(guard.snapshot())
        })
        .unwrap_or(BackendConnectionInfo {
            port: None,
            token: None,
            status: "stopped".to_string(),
            error: Some(reason),
            log_dir: None,
        });
    emit_backend_status(app, &snapshot);
    snapshot
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_fs::init())
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            // log in release builds too — the sidecar/tray/shortcut warnings
            // below must be visible when a packaged app misbehaves
            app.handle().plugin(
                tauri_plugin_log::Builder::default()
                    .level(log::LevelFilter::Info)
                    .build(),
            )?;

            let log_dir = app
                .path()
                .app_log_dir()
                .ok()
                .map(|p| p.to_string_lossy().to_string());

            // Register BackendState BEFORE spawning the sidecar so the event
            // drain task never races with app.manage().
            app.manage(BackendState::new(cfg!(dev), log_dir));

            if !cfg!(dev) {
                let _ = start_managed_backend(app.handle());
            }

            // system tray: show/quit — non-fatal: on desktops without an
            // appindicator runtime the tray can't be created, and that must
            // not keep the app from starting
            let show = MenuItem::with_id(app, "show", "Show Meditations", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &quit])?;
            let mut tray = TrayIconBuilder::new()
                .tooltip("Meditations")
                .menu(&menu)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => show_main(app),
                    "quit" => app.exit(0),
                    _ => {}
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            if let Err(err) = tray.build(app) {
                log::warn!("system tray unavailable: {err}");
            }

            // Super+Shift+A: quick add — focus the app from anywhere
            if let Err(err) = app.handle().plugin(
                ShortcutBuilder::new()
                    .with_shortcuts(["super+shift+a"])?
                    .with_handler(|app, _shortcut, event| {
                        if event.state == ShortcutState::Pressed {
                            show_main(app);
                            let _ = app.emit("focus-quick-add", ());
                        }
                    })
                    .build(),
            ) {
                log::warn!("global shortcut unavailable: {err}");
            }

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            backend_port,
            backend_connection,
            restart_backend
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app_handle, event| {
            if let RunEvent::Exit = event {
                graceful_stop_backend(app_handle);
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn generate_launch_token_is_64_char_unique_hex() {
        let a = generate_launch_token().expect("token a");
        let b = generate_launch_token().expect("token b");
        assert_eq!(a.len(), 64);
        assert_eq!(b.len(), 64);
        assert!(a.chars().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()));
        assert_ne!(a, b);
    }

    #[test]
    fn sidecar_binary_path_resolves_resource_layout() {
        let base = Path::new("/opt/meditations/resources");
        let resolved = sidecar_binary_path(base);
        #[cfg(windows)]
        let expected = base.join("binaries").join("meditations-backend").join("meditations-backend.exe");
        #[cfg(not(windows))]
        let expected = base.join("binaries").join("meditations-backend").join("meditations-backend");
        assert_eq!(resolved, expected);
    }

    #[test]
    fn backend_state_defaults_match_mode() {
        let dev = BackendState::new(true, Some("/tmp/logs".into())).snapshot();
        assert_eq!(dev.status, "dev");
        assert!(dev.port.is_none());
        assert!(dev.token.is_none());
        assert_eq!(dev.log_dir.as_deref(), Some("/tmp/logs"));

        let prod = BackendState::new(false, None).snapshot();
        assert_eq!(prod.status, "stopped");
    }

    #[test]
    fn shutdown_request_includes_bearer_token_when_present() {
        let with_tok = build_shutdown_request(8123, Some("secret-tok"));
        assert!(with_tok.starts_with("POST /api/internal/shutdown HTTP/1.1\r\n"));
        assert!(with_tok.contains("Host: 127.0.0.1:8123\r\n"));
        assert!(with_tok.contains("Authorization: Bearer secret-tok\r\n"));

        let without_tok = build_shutdown_request(8123, None);
        assert!(!without_tok.contains("Authorization:"));

        let empty_tok = build_shutdown_request(8123, Some(""));
        assert!(!empty_tok.contains("Authorization:"));
    }

    #[test]
    fn legacy_db_import_respects_existing_and_wal_guards() {
        let dir = std::env::temp_dir().join(format!(
            "meditations-legacy-test-{}",
            generate_launch_token().unwrap()
        ));
        std::fs::create_dir_all(&dir).unwrap();
        let legacy = dir.join("legacy.db");
        let target = dir.join("journal.db");
        std::fs::write(&legacy, b"legacy-sqlite-bytes").unwrap();

        // Blocks when -wal exists
        let wal = PathBuf::from(format!("{}-wal", legacy.display()));
        std::fs::write(&wal, b"wal").unwrap();
        assert!(maybe_import_legacy_db(&legacy, &target).is_err());
        assert!(!target.exists());
        std::fs::remove_file(&wal).unwrap();

        // Blocks when -shm exists
        let shm = PathBuf::from(format!("{}-shm", legacy.display()));
        std::fs::write(&shm, b"shm").unwrap();
        assert!(maybe_import_legacy_db(&legacy, &target).is_err());
        assert!(!target.exists());
        std::fs::remove_file(&shm).unwrap();

        // Copies cleanly when unencumbered
        assert_eq!(maybe_import_legacy_db(&legacy, &target), Ok(true));
        assert_eq!(std::fs::read(&target).unwrap(), b"legacy-sqlite-bytes");

        // Does not overwrite existing target
        std::fs::write(&legacy, b"changed").unwrap();
        assert_eq!(maybe_import_legacy_db(&legacy, &target), Ok(false));
        assert_eq!(std::fs::read(&target).unwrap(), b"legacy-sqlite-bytes");

        let _ = std::fs::remove_dir_all(&dir);
    }
}
