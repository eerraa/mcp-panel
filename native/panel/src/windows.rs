//! Win32 integration. The gateway deliberately does not link the UI code.
use panel_core::{Result, config::text};
use serde_json::Value;
use std::{
    cell::RefCell,
    collections::HashSet,
    net::{Ipv4Addr, Ipv6Addr},
    ptr::{null, null_mut},
};
use tokio_util::sync::CancellationToken;
use windows_sys::Win32::{
    Foundation::{HWND, LPARAM, LRESULT, POINT, WPARAM},
    NetworkManagement::IpHelper::*,
    Networking::WinSock::{AF_INET, AF_INET6},
    System::{Com::*, LibraryLoader::GetModuleHandleW},
    UI::{
        Controls::{Dialogs::*, *},
        Shell::*,
        WindowsAndMessaging::*,
    },
};
fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain([0]).collect()
}
fn string(v: &[u16]) -> String {
    String::from_utf16_lossy(&v[..v.iter().position(|c| *c == 0).unwrap_or(v.len())])
}

pub fn open(port: u16) {
    let url = wide(&format!("http://127.0.0.1:{port}/"));
    // SAFETY: generated loopback URL, valid NUL-terminated strings.
    unsafe {
        ShellExecuteW(
            null_mut(),
            wide("open").as_ptr(),
            url.as_ptr(),
            null(),
            null(),
            SW_SHOWNORMAL,
        );
    }
}
pub fn alert(msg: &str) {
    unsafe {
        MessageBoxW(
            null_mut(),
            wide(msg).as_ptr(),
            wide("MCP Panel").as_ptr(),
            MB_ICONERROR | MB_OK,
        );
    }
}

pub fn approve(request: &Value, ko: bool) -> bool {
    let Some([profile, server, tool, arguments]) = request.as_array().map(Vec::as_slice) else {
        return false;
    };
    if !profile.is_string() || !server.is_string() || !tool.is_string() || !arguments.is_object() {
        return false;
    }
    let tr = |en, kr| wide(if ko { kr } else { en });
    let title = tr("MCP Panel  ·  Confirm run", "MCP Panel  ·  실행 확인");
    let prompt = tr("Run this tool once?", "이 도구를 한 번 실행할까요?");
    let detail = tr("Show arguments", "인수 보기");
    let deny = tr("Deny", "거부");
    let allow = tr("Allow once", "한 번 허용");
    let note = if ko {
        "요청 인수에 개인 정보가 포함될 수 있습니다. 90초 후 자동으로 거부됩니다."
    } else {
        "Arguments may contain private data. Auto-denied after 90 seconds."
    };
    let info = wide(&format!(
        "{}  /  {}\n{}\n\n{note}",
        text(profile).escape_debug(),
        text(server).escape_debug(),
        text(tool).escape_default()
    ));
    let args = wide(&serde_json::to_string_pretty(arguments).unwrap());
    let buttons = [
        TASKDIALOG_BUTTON {
            nButtonID: IDCANCEL,
            pszButtonText: deny.as_ptr(),
        },
        TASKDIALOG_BUTTON {
            nButtonID: 1001,
            pszButtonText: allow.as_ptr(),
        },
    ];
    unsafe extern "system" fn callback(
        hwnd: HWND,
        msg: u32,
        t: WPARAM,
        _: LPARAM,
        _: isize,
    ) -> i32 {
        if msg == TDN_TIMER as u32 && t >= 90_000 {
            unsafe {
                PostMessageW(hwnd, TDM_CLICK_BUTTON as u32, IDCANCEL as usize, 0);
            }
        }
        if msg == TDN_CREATED as u32 {
            unsafe {
                SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE);
            }
        }
        0
    }
    let cfg = TASKDIALOGCONFIG {
        cbSize: size_of::<TASKDIALOGCONFIG>() as u32,
        dwFlags: TDF_ALLOW_DIALOG_CANCELLATION | TDF_CALLBACK_TIMER,
        pszWindowTitle: title.as_ptr(),
        pszMainInstruction: prompt.as_ptr(),
        pszContent: info.as_ptr(),
        pszExpandedInformation: args.as_ptr(),
        pszExpandedControlText: detail.as_ptr(),
        pszCollapsedControlText: detail.as_ptr(),
        nDefaultButton: IDCANCEL,
        cButtons: 2,
        pButtons: buttons.as_ptr(),
        pfCallback: Some(callback),
        cxWidth: 300,
        ..Default::default()
    };
    let mut choice = 0;
    // All strings and buttons remain alive until this synchronous dialog returns.
    unsafe { TaskDialogIndirect(&cfg, &mut choice, null_mut(), null_mut()) == 0 && choice == 1001 }
}

pub fn pick_file(kind: &str) -> Result<Option<String>> {
    let filter = match kind {
        "exe" => "Programs\0*.exe;*.cmd;*.bat;*.com\0",
        "json" => "JSON\0*.json\0",
        "import" => "MCP settings\0*.json;*.toml\0",
        "any" => "",
        _ => return Err("Unknown file type.".into()),
    };
    let filter = wide(&format!("{filter}All files\0*.*\0"));
    let mut buf = vec![0u16; 32768];
    let mut info = OPENFILENAMEW {
        lStructSize: size_of::<OPENFILENAMEW>() as u32,
        lpstrFilter: filter.as_ptr(),
        nFilterIndex: 1,
        lpstrFile: buf.as_mut_ptr(),
        nMaxFile: buf.len() as u32,
        Flags: OFN_FILEMUSTEXIST | OFN_NOCHANGEDIR,
        ..Default::default()
    };
    unsafe {
        if GetOpenFileNameW(&mut info) != 0 {
            return Ok(Some(string(&buf)));
        }
        if CommDlgExtendedError() != 0 {
            return Err("Could not open Windows file picker.".into());
        }
    }
    Ok(None)
}
pub fn pick_folder() -> Result<Option<String>> {
    let mut buf = vec![0u16; 32768];
    let info = BROWSEINFOW {
        pszDisplayName: buf.as_mut_ptr(),
        ulFlags: 0x51,
        ..Default::default()
    };
    // Caller dispatches on a dedicated blocking thread. Release COM and the PIDL on every path.
    unsafe {
        if CoInitializeEx(null(), COINIT_APARTMENTTHREADED as u32) < 0 {
            return Err("Could not initialize the folder picker.".into());
        }
        let pidl = SHBrowseForFolderW(&info);
        let result = if pidl.is_null() {
            Ok(None)
        } else {
            let ok = SHGetPathFromIDListEx(pidl, buf.as_mut_ptr(), buf.len() as u32, 0);
            CoTaskMemFree(pidl.cast());
            if ok == 0 {
                Err("Could not open the selected folder.".into())
            } else {
                Ok(Some(string(&buf)))
            }
        };
        CoUninitialize();
        result
    }
}

// Inspect local OS listener rows only for the explicitly configured ports.
// No socket is opened to a registered service.
pub fn listeners(ports: &HashSet<u16>) -> Option<HashSet<(String, u16)>> {
    let mut active = HashSet::new();
    if ports.is_empty() {
        return Some(active);
    }
    for family in [AF_INET, AF_INET6] {
        let mut buf = vec![0u32; 1024];
        let mut done = false;
        for _ in 0..4 {
            let mut size = (buf.len() * 4) as u32;
            let code = unsafe {
                GetExtendedTcpTable(
                    buf.as_mut_ptr().cast(),
                    &mut size,
                    0,
                    family as u32,
                    TCP_TABLE_OWNER_PID_LISTENER,
                    0,
                )
            };
            if code == 0 {
                done = true;
                break;
            }
            if code != 122 {
                return None;
            }
            buf.resize((size as usize).div_ceil(4), 0);
        }
        if !done {
            return None;
        }
        let width = if family == AF_INET {
            size_of::<MIB_TCPROW_OWNER_PID>()
        } else {
            size_of::<MIB_TCP6ROW_OWNER_PID>()
        };
        if buf[0] as usize > (buf.len() - 1) * 4 / width {
            return None;
        }
        for i in 0..buf[0] as usize {
            // The table starts after a DWORD count. Both row types have DWORD alignment.
            let (addr, port) = unsafe {
                let ptr = buf.as_ptr().add(1 + i * width / 4);
                if family == AF_INET {
                    let r = &*ptr.cast::<MIB_TCPROW_OWNER_PID>();
                    (
                        Ipv4Addr::from(r.dwLocalAddr.to_ne_bytes()).to_string(),
                        r.dwLocalPort,
                    )
                } else {
                    let r = &*ptr.cast::<MIB_TCP6ROW_OWNER_PID>();
                    (Ipv6Addr::from(r.ucLocalAddr).to_string(), r.dwLocalPort)
                }
            };
            let port = u16::from_be(port as u16);
            if ports.contains(&port) {
                active.insert((addr, port));
            }
        }
    }
    Some(active)
}

const NOTIFY: u32 = WM_APP + 1;
thread_local! {static TRAY:RefCell<Option<(u16,CancellationToken,bool)>>=const{RefCell::new(None)};}
unsafe extern "system" fn dispatch(hwnd: HWND, msg: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    if msg == NOTIFY {
        let Some((port, stop, ko)) = TRAY.with(|state| state.borrow().clone()) else {
            return 0;
        };
        match l as u32 {
            WM_LBUTTONDBLCLK => open(port),
            WM_RBUTTONUP => unsafe {
                let mut pt = POINT::default();
                GetCursorPos(&mut pt);
                let menu = CreatePopupMenu();
                if !menu.is_null() {
                    AppendMenuW(
                        menu,
                        MF_STRING,
                        1,
                        wide(if ko {
                            "MCP Panel 열기"
                        } else {
                            "Open MCP Panel"
                        })
                        .as_ptr(),
                    );
                    AppendMenuW(
                        menu,
                        MF_STRING,
                        2,
                        wide(if ko { "종료" } else { "Exit" }).as_ptr(),
                    );
                    SetForegroundWindow(hwnd);
                    let result = TrackPopupMenu(
                        menu,
                        TPM_RETURNCMD | TPM_RIGHTBUTTON,
                        pt.x,
                        pt.y,
                        0,
                        hwnd,
                        null(),
                    );
                    DestroyMenu(menu);
                    if result == 1 {
                        open(port)
                    } else if result == 2 {
                        stop.cancel();
                    }
                }
            },
            _ => (),
        }
        return 0;
    }
    if msg == WM_CLOSE {
        unsafe { PostQuitMessage(0) };
        return 0;
    }
    unsafe { DefWindowProcW(hwnd, msg, w, l) }
}

pub fn tray(port: u16, stop: CancellationToken, ko: bool) {
    let class = wide("MCPPanelNotificationWindow");
    TRAY.with(|state| *state.borrow_mut() = Some((port, stop.clone(), ko)));
    // All window and menu operations run on this thread. A timer wakes the
    // message loop on HTTP shutdown without passing HWNDs across threads.
    unsafe {
        let instance = GetModuleHandleW(null());
        let cls = WNDCLASSW {
            lpfnWndProc: Some(dispatch),
            hInstance: instance,
            lpszClassName: class.as_ptr(),
            ..Default::default()
        };
        if RegisterClassW(&cls) == 0 {
            return;
        }
        let hwnd = CreateWindowExW(
            0,
            class.as_ptr(),
            wide("MCP Panel").as_ptr(),
            0,
            0,
            0,
            0,
            0,
            null_mut(),
            null_mut(),
            instance,
            null(),
        );
        if !hwnd.is_null() {
            // winresource assigns MAKEINTRESOURCEW(1) to the application icon.
            let icon = LoadIconW(instance, std::ptr::without_provenance::<u16>(1));
            let mut tip = [0u16; 128];
            let name = wide("MCP Panel");
            tip[..name.len()].copy_from_slice(&name);
            let data = NOTIFYICONDATAW {
                cbSize: size_of::<NOTIFYICONDATAW>() as u32,
                hWnd: hwnd,
                uID: 1,
                uFlags: NIF_ICON | NIF_MESSAGE | NIF_TIP,
                uCallbackMessage: NOTIFY,
                hIcon: icon,
                szTip: tip,
                ..Default::default()
            };
            if Shell_NotifyIconW(NIM_ADD, &data) != 0 {
                SetTimer(hwnd, 1, 250, None);
                let mut msg = MSG::default();
                while !stop.is_cancelled() && GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
                    TranslateMessage(&msg);
                    DispatchMessageW(&msg);
                }
                KillTimer(hwnd, 1);
                Shell_NotifyIconW(NIM_DELETE, &data);
            }
            DestroyWindow(hwnd);
        }
        UnregisterClassW(class.as_ptr(), instance);
    }
}
