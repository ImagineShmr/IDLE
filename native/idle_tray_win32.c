#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN

#include <windows.h>
#include <objbase.h>
#include <shellapi.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <dwmapi.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <math.h>

// Exported by Blood's pkg/ui/win/shell_win.c linked into the same executable.
extern void *blood_win_hwnd_for_host(uint64_t host);
extern uint32_t blood_win_set_titlebar(
    void *hwnd,
    float height_pt,
    uint32_t flags,
    const float *client_rects_xywh,
    uint32_t rect_count
);
extern uint32_t blood_win_set_window_icon(void *hwnd, const uint8_t *rgba, uint32_t w, uint32_t h);
extern uint32_t blood_win_system_appearance(uint32_t *out_words, uint32_t cap);

#ifndef DWMWA_WINDOW_CORNER_PREFERENCE
#define DWMWA_WINDOW_CORNER_PREFERENCE 33
#endif
#ifndef DWMWA_BORDER_COLOR
#define DWMWA_BORDER_COLOR 34
#endif
#ifndef DWMWCP_ROUND
#define DWMWCP_ROUND 2
#endif
#ifndef BLOOD_WIN_APPEARANCE_REDUCE_MOTION
#define BLOOD_WIN_APPEARANCE_REDUCE_MOTION 0x10u
#endif

#define WM_APP_TRAY       (WM_APP + 201)

#define IDM_TRAY_OPEN     2001
#define IDM_TRAY_LAUNCH   2002
#define IDM_TRAY_PAUSE    2003
#define IDM_TRAY_DICTATE  2004
#define IDM_TRAY_QUIT     2005

// Tray event codes returned by idle_tray_poll_event().
#define IDLE_TRAY_EV_NONE     0
#define IDLE_TRAY_EV_OPEN     1
#define IDLE_TRAY_EV_TOGGLE   2
#define IDLE_TRAY_EV_LAUNCH   3
#define IDLE_TRAY_EV_PAUSE    4
#define IDLE_TRAY_EV_DICTATE  5
#define IDLE_TRAY_EV_QUIT     6

#define TRAY_EV_CAP 16

static int g_tray_inited = 0;
static HWND g_tray_host_hwnd = NULL;
static UINT g_wm_taskbar_created = 0;
static HICON g_tray_icons[4] = { NULL, NULL, NULL, NULL };
static int32_t g_tray_mode = 0;
static int g_tray_added = 0;

static int32_t g_ev_queue[TRAY_EV_CAP];
static size_t g_ev_head = 0;
static size_t g_ev_count = 0;

static void push_tray_ev(int32_t ev) {
    if (ev == IDLE_TRAY_EV_NONE) return;
    if (g_ev_count == TRAY_EV_CAP) {
        g_ev_head = (g_ev_head + 1) % TRAY_EV_CAP;
        g_ev_count--;
    }
    size_t tail = (g_ev_head + g_ev_count) % TRAY_EV_CAP;
    g_ev_queue[tail] = ev;
    g_ev_count++;
}

static wchar_t *utf8_to_wide_dup(const uint8_t *s, size_t len) {
    if (!s || len == 0) {
        return (wchar_t *)calloc(1, sizeof(wchar_t));
    }
    int wlen = MultiByteToWideChar(CP_UTF8, 0, (const char *)s, (int)len, NULL, 0);
    if (wlen <= 0) {
        return (wchar_t *)calloc(1, sizeof(wchar_t));
    }
    wchar_t *wbuf = (wchar_t *)malloc((size_t)(wlen + 1) * sizeof(wchar_t));
    if (!wbuf) return NULL;
    MultiByteToWideChar(CP_UTF8, 0, (const char *)s, (int)len, wbuf, wlen);
    wbuf[wlen] = L'\0';
    return wbuf;
}

// Renders minimalist dark zinc rounded square + 3-bar waveform glyph.
// mode < 0 omits the status dot (app/window/Start Menu icon).
// mode 0..3 draws status dot: 0=listening green, 1=paused gray, 2=warn amber, 3=dictating blue.
static void render_idle_icon_pixels(uint8_t *out, int size_px, int32_t mode, int bgra_order) {
    uint32_t dot_r = 0x22, dot_g = 0xC5, dot_b = 0x5E;
    if (mode == 1) {
        dot_r = 0x71; dot_g = 0x71; dot_b = 0x7A;
    } else if (mode == 2) {
        dot_r = 0xF5; dot_g = 0x9E; dot_b = 0x0B;
    } else if (mode == 3) {
        dot_r = 0x3B; dot_g = 0x82; dot_b = 0xF6;
    }

    const float s = (float)size_px;
    const float margin = s * 0.06f;
    const float box_min = margin;
    const float box_max = s - margin - 1.0f;
    const float radius = s * 0.24f;
    const float border_band = s >= 48.0f ? s * 0.045f : 1.35f;

    const float dot_cx = s * 0.78f;
    const float dot_cy = s * 0.78f;
    const float dot_rad = s * 0.20f;
    const float ring_rad = dot_rad + (s >= 24.0f ? 1.8f : 1.1f);

    for (int y = 0; y < size_px; y++) {
        for (int x = 0; x < size_px; x++) {
            float fx = (float)x;
            float fy = (float)y;

            float cx = (box_min + box_max) * 0.5f;
            float cy = (box_min + box_max) * 0.5f;
            float hx = (box_max - box_min) * 0.5f - radius;
            float hy = (box_max - box_min) * 0.5f - radius;
            float qx = (fx > cx ? fx - cx : cx - fx) - hx;
            float qy = (fy > cy ? fy - cy : cy - fy) - hy;
            float dx = qx > 0.0f ? qx : 0.0f;
            float dy = qy > 0.0f ? qy : 0.0f;
            float qmax = qx > qy ? qx : qy;
            if (qmax > 0.0f) qmax = 0.0f;
            float dist_sq = dx * dx + dy * dy;
            float dist = (dist_sq > 0.0f ? sqrtf(dist_sq) : 0.0f) + qmax - radius;

            uint32_t out_a = 0, out_r = 0, out_g = 0, out_b = 0;
            if (dist < 0.7f) {
                float cov = dist < -0.7f ? 1.0f : (0.7f - dist) / 1.4f;
                if (cov < 0.0f) cov = 0.0f;
                if (cov > 1.0f) cov = 1.0f;

                if (dist > -border_band) {
                    out_r = 0x3F; out_g = 0x3F; out_b = 0x46;
                } else {
                    out_r = 0x18; out_g = 0x18; out_b = 0x1B;
                }
                out_a = (uint32_t)(cov * 255.0f + 0.5f);

                float nx = fx / s;
                float ny = fy / s;
                int in_bar = 0;
                if (nx >= 0.25f && nx <= 0.35f && ny >= 0.36f && ny <= 0.64f) in_bar = 1;
                if (nx >= 0.43f && nx <= 0.53f && ny >= 0.23f && ny <= 0.77f) in_bar = 1;
                if (nx >= 0.61f && nx <= 0.71f && ny >= 0.32f && ny <= 0.68f) in_bar = 1;
                if (in_bar && cov > 0.85f) {
                    out_r = 0xFA; out_g = 0xFA; out_b = 0xFA;
                }
            }

            if (mode >= 0) {
                float ddx = fx - dot_cx;
                float ddy = fy - dot_cy;
                float ddist = sqrtf(ddx * ddx + ddy * ddy);
                if (ddist <= ring_rad) {
                    if (ddist <= dot_rad) {
                        out_a = 0xFF;
                        out_r = dot_r; out_g = dot_g; out_b = dot_b;
                    } else if (ddist <= dot_rad + 0.7f) {
                        float t = (ddist - dot_rad) / 0.7f;
                        out_a = 0xFF;
                        out_r = (uint32_t)(dot_r * (1.0f - t) + 0x18 * t);
                        out_g = (uint32_t)(dot_g * (1.0f - t) + 0x18 * t);
                        out_b = (uint32_t)(dot_b * (1.0f - t) + 0x1B * t);
                    } else {
                        out_a = 0xFF;
                        out_r = 0x18; out_g = 0x18; out_b = 0x1B;
                    }
                }
            }

            uint8_t *px = out + ((size_t)y * (size_t)size_px + (size_t)x) * 4u;
            if (bgra_order) {
                px[0] = (uint8_t)out_b;
                px[1] = (uint8_t)out_g;
                px[2] = (uint8_t)out_r;
                px[3] = (uint8_t)out_a;
            } else {
                px[0] = (uint8_t)out_r;
                px[1] = (uint8_t)out_g;
                px[2] = (uint8_t)out_b;
                px[3] = (uint8_t)out_a;
            }
        }
    }
}

static HICON create_tray_icon(int size_px, int32_t mode) {
    BITMAPV5HEADER bi;
    memset(&bi, 0, sizeof(bi));
    bi.bV5Size = sizeof(bi);
    bi.bV5Width = size_px;
    bi.bV5Height = -size_px;
    bi.bV5Planes = 1;
    bi.bV5BitCount = 32;
    bi.bV5Compression = BI_BITFIELDS;
    bi.bV5RedMask   = 0x00FF0000;
    bi.bV5GreenMask = 0x0000FF00;
    bi.bV5BlueMask  = 0x000000FF;
    bi.bV5AlphaMask = 0xFF000000;

    void *bits = NULL;
    HDC screen_dc = GetDC(NULL);
    HBITMAP color_bmp = CreateDIBSection(screen_dc, (BITMAPINFO *)&bi, DIB_RGB_COLORS, &bits, NULL, 0);
    if (screen_dc) ReleaseDC(NULL, screen_dc);
    if (!color_bmp || !bits) {
        if (color_bmp) DeleteObject(color_bmp);
        return NULL;
    }

    render_idle_icon_pixels((uint8_t *)bits, size_px, mode, 1);

    HBITMAP mask_bmp = CreateBitmap(size_px, size_px, 1, 1, NULL);
    ICONINFO ii;
    memset(&ii, 0, sizeof(ii));
    ii.fIcon = TRUE;
    ii.hbmColor = color_bmp;
    ii.hbmMask = mask_bmp;
    HICON icon = CreateIconIndirect(&ii);

    DeleteObject(color_bmp);
    if (mask_bmp) DeleteObject(mask_bmp);
    return icon;
}

static const wchar_t *tray_tooltip_for_mode(int32_t mode) {
    switch (mode) {
        case 1: return L"Idle \u2014 Paused";
        case 2: return L"Idle \u2014 No microphone";
        case 3: return L"Idle \u2014 Dictating";
        default: return L"Idle \u2014 Listening";
    }
}

static void register_or_update_tray_icon(DWORD action) {
    if (!g_tray_host_hwnd) return;
    int32_t m = g_tray_mode;
    if (m < 0 || m > 3) m = 0;

    NOTIFYICONDATAW nid;
    memset(&nid, 0, sizeof(nid));
    nid.cbSize = sizeof(nid);
    nid.hWnd = g_tray_host_hwnd;
    nid.uID = 1;
    nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
    nid.uCallbackMessage = WM_APP_TRAY;
    nid.hIcon = g_tray_icons[m];
    wcsncpy_s(nid.szTip, sizeof(nid.szTip) / sizeof(nid.szTip[0]), tray_tooltip_for_mode(m), _TRUNCATE);

    if (Shell_NotifyIconW(action, &nid)) {
        if (action == NIM_ADD) g_tray_added = 1;
    } else if (action == NIM_MODIFY && !g_tray_added) {
        if (Shell_NotifyIconW(NIM_ADD, &nid)) {
            g_tray_added = 1;
        }
    }
}

static void show_tray_context_menu(void) {
    if (!g_tray_host_hwnd) return;
    HMENU menu = CreatePopupMenu();
    if (!menu) return;

    AppendMenuW(menu, MF_STRING, IDM_TRAY_OPEN, L"Open Idle");
    AppendMenuW(menu, MF_SEPARATOR, 0, NULL);
    AppendMenuW(menu, MF_STRING, IDM_TRAY_LAUNCH, L"Launch");
    AppendMenuW(menu, MF_STRING, IDM_TRAY_PAUSE, g_tray_mode == 1 ? L"Resume" : L"Pause");
    AppendMenuW(menu, MF_STRING, IDM_TRAY_DICTATE, L"Dictate");
    AppendMenuW(menu, MF_SEPARATOR, 0, NULL);
    AppendMenuW(menu, MF_STRING, IDM_TRAY_QUIT, L"Quit");
    SetMenuDefaultItem(menu, IDM_TRAY_OPEN, FALSE);

    POINT pt;
    GetCursorPos(&pt);
    SetForegroundWindow(g_tray_host_hwnd);
    TrackPopupMenuEx(menu, TPM_RIGHTBUTTON | TPM_BOTTOMALIGN, pt.x, pt.y, g_tray_host_hwnd, NULL);
    PostMessageW(g_tray_host_hwnd, WM_NULL, 0, 0);
    DestroyMenu(menu);
}

static LRESULT CALLBACK tray_host_wnd_proc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam) {
    if (g_wm_taskbar_created && msg == g_wm_taskbar_created) {
        g_tray_added = 0;
        register_or_update_tray_icon(NIM_ADD);
        return 0;
    }

    switch (msg) {
        case WM_APP_TRAY: {
            UINT ev = (UINT)lParam;
            if (ev == WM_LBUTTONDBLCLK) {
                push_tray_ev(IDLE_TRAY_EV_OPEN);
            } else if (ev == WM_LBUTTONUP) {
                push_tray_ev(IDLE_TRAY_EV_TOGGLE);
            } else if (ev == WM_RBUTTONUP || ev == WM_CONTEXTMENU) {
                show_tray_context_menu();
            }
            return 0;
        }
        case WM_COMMAND: {
            switch (LOWORD(wParam)) {
                case IDM_TRAY_OPEN:    push_tray_ev(IDLE_TRAY_EV_OPEN); break;
                case IDM_TRAY_LAUNCH:  push_tray_ev(IDLE_TRAY_EV_LAUNCH); break;
                case IDM_TRAY_PAUSE:   push_tray_ev(IDLE_TRAY_EV_PAUSE); break;
                case IDM_TRAY_DICTATE: push_tray_ev(IDLE_TRAY_EV_DICTATE); break;
                case IDM_TRAY_QUIT:    push_tray_ev(IDLE_TRAY_EV_QUIT); break;
                default: break;
            }
            return 0;
        }
        default:
            break;
    }
    return DefWindowProcW(hwnd, msg, wParam, lParam);
}

int32_t idle_tray_init(void) {
    if (g_tray_inited) return 0;
    FreeConsole();

    g_wm_taskbar_created = RegisterWindowMessageW(L"TaskbarCreated");
    HINSTANCE hinst = GetModuleHandleW(NULL);

    WNDCLASSEXW wc;
    memset(&wc, 0, sizeof(wc));
    wc.cbSize = sizeof(wc);
    wc.lpfnWndProc = tray_host_wnd_proc;
    wc.hInstance = hinst;
    wc.lpszClassName = L"IdleTrayHostWnd";
    RegisterClassExW(&wc);

    int sm_cx = GetSystemMetrics(SM_CXSMICON);
    if (sm_cx < 16) sm_cx = 16;
    for (int32_t m = 0; m < 4; m++) {
        g_tray_icons[m] = create_tray_icon(sm_cx, m);
    }

    // Normal hidden top-level window so Explorer's TaskbarCreated broadcast arrives.
    g_tray_host_hwnd = CreateWindowExW(
        0, L"IdleTrayHostWnd", L"IdleTrayHost",
        WS_OVERLAPPEDWINDOW, 0, 0, 0, 0,
        NULL, NULL, hinst, NULL
    );
    if (!g_tray_host_hwnd) {
        for (int i = 0; i < 4; i++) {
            if (g_tray_icons[i]) { DestroyIcon(g_tray_icons[i]); g_tray_icons[i] = NULL; }
        }
        return -1;
    }

    g_tray_mode = 0;
    register_or_update_tray_icon(NIM_ADD);
    g_tray_inited = 1;
    return 0;
}

void idle_tray_pump(void) {
    if (!g_tray_inited) return;
    MSG msg;
    while (PeekMessageW(&msg, g_tray_host_hwnd, 0, 0, PM_REMOVE)) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
}

int32_t idle_tray_poll_event(void) {
    if (g_ev_count == 0) return IDLE_TRAY_EV_NONE;
    int32_t ev = g_ev_queue[g_ev_head];
    g_ev_head = (g_ev_head + 1) % TRAY_EV_CAP;
    g_ev_count--;
    return ev;
}

void idle_tray_set_status(int32_t mode) {
    if (mode < 0 || mode > 3) mode = 0;
    if (g_tray_mode == mode && g_tray_added) return;
    g_tray_mode = mode;
    if (g_tray_inited) {
        register_or_update_tray_icon(NIM_MODIFY);
    }
}

void idle_tray_shutdown(void) {
    if (!g_tray_inited) return;
    if (g_tray_host_hwnd && g_tray_added) {
        NOTIFYICONDATAW nid;
        memset(&nid, 0, sizeof(nid));
        nid.cbSize = sizeof(nid);
        nid.hWnd = g_tray_host_hwnd;
        nid.uID = 1;
        Shell_NotifyIconW(NIM_DELETE, &nid);
        g_tray_added = 0;
    }
    if (g_tray_host_hwnd) {
        DestroyWindow(g_tray_host_hwnd);
        g_tray_host_hwnd = NULL;
    }
    for (int i = 0; i < 4; i++) {
        if (g_tray_icons[i]) { DestroyIcon(g_tray_icons[i]); g_tray_icons[i] = NULL; }
    }
    g_ev_head = 0;
    g_ev_count = 0;
    g_tray_inited = 0;
}

// Applies native Windows 11 unified titlebar (46x32 flush Fluent caption buttons) + app icon.
int32_t idle_ui_apply_main_chrome(
    uint64_t ui_host,
    float titlebar_h,
    float ex_x,
    float ex_y,
    float ex_w,
    float ex_h
) {
    void *hwnd = blood_win_hwnd_for_host(ui_host);
    if (!hwnd) return -1;

    float rect[4] = { ex_x, ex_y, ex_w, ex_h };
    blood_win_set_titlebar(hwnd, titlebar_h, 0u, rect, 1u);

    DWORD pref = DWMWCP_ROUND;
    DwmSetWindowAttribute((HWND)hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, &pref, sizeof(pref));
    COLORREF border = RGB(0xE4, 0xE4, 0xE7);
    DwmSetWindowAttribute((HWND)hwnd, DWMWA_BORDER_COLOR, &border, sizeof(border));

    uint8_t rgba[32 * 32 * 4];
    render_idle_icon_pixels(rgba, 32, -1, 0);
    blood_win_set_window_icon(hwnd, rgba, 32u, 32u);
    return 0;
}

int32_t idle_ui_apply_tray_chrome(uint64_t ui_host, int32_t logical_w, int32_t logical_h) {
    HWND hwnd = (HWND)blood_win_hwnd_for_host(ui_host);
    if (!hwnd) return -1;

    RECT anchor;
    memset(&anchor, 0, sizeof(anchor));
    NOTIFYICONIDENTIFIER nii;
    memset(&nii, 0, sizeof(nii));
    nii.cbSize = sizeof(nii);
    nii.hWnd = g_tray_host_hwnd;
    nii.uID = 1;
    POINT pt;
    GetCursorPos(&pt);
    if (!g_tray_host_hwnd || FAILED(Shell_NotifyIconGetRect(&nii, &anchor))) {
        anchor.left = pt.x;
        anchor.right = pt.x;
        anchor.top = pt.y;
        anchor.bottom = pt.y;
    }

    POINT ref_pt = { (anchor.left + anchor.right) / 2, (anchor.top + anchor.bottom) / 2 };
    HMONITOR mon = MonitorFromPoint(ref_pt, MONITOR_DEFAULTTONEAREST);
    MONITORINFO mi;
    mi.cbSize = sizeof(mi);
    RECT work;
    if (GetMonitorInfoW(mon, &mi)) {
        work = mi.rcWork;
    } else {
        SystemParametersInfoW(SPI_GETWORKAREA, 0, &work, 0);
    }

    UINT dpi = 96;
    HMODULE shcore = LoadLibraryW(L"shcore.dll");
    if (shcore) {
        typedef HRESULT (WINAPI *GetDpiForMonFn)(HMONITOR, int, UINT *, UINT *);
        GetDpiForMonFn fn = (GetDpiForMonFn)(void *)GetProcAddress(shcore, "GetDpiForMonitor");
        if (fn) {
            UINT dx = 96, dy = 96;
            if (SUCCEEDED(fn(mon, 0, &dx, &dy)) && dx >= 96) dpi = dx;
        }
        FreeLibrary(shcore);
    }

    int w = MulDiv(logical_w, (int)dpi, 96);
    int h = MulDiv(logical_h, (int)dpi, 96);
    int gap = MulDiv(8, (int)dpi, 96);

    int x = ref_pt.x - w / 2;
    if (x + w > work.right - gap) x = work.right - gap - w;
    if (x < work.left + gap) x = work.left + gap;

    int y = (anchor.bottom <= work.top + MulDiv(80, (int)dpi, 96))
        ? (work.top + gap)
        : (work.bottom - gap - h);
    if (y < work.top + gap) y = work.top + gap;
    if (y + h > work.bottom - gap) y = work.bottom - gap - h;

    DWORD pref = DWMWCP_ROUND;
    DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, &pref, sizeof(pref));
    COLORREF border = RGB(0xE4, 0xE4, 0xE7);
    DwmSetWindowAttribute(hwnd, DWMWA_BORDER_COLOR, &border, sizeof(border));

    LONG_PTR ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
    ex |= WS_EX_TOOLWINDOW | WS_EX_TOPMOST;
    ex &= ~WS_EX_APPWINDOW;
    SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex);

    SetWindowPos(hwnd, HWND_TOPMOST, x, y, w, h, SWP_SHOWWINDOW | SWP_FRAMECHANGED);
    SetForegroundWindow(hwnd);
    return 0;
}

int32_t idle_ui_reduce_motion(void) {
    uint32_t words[10];
    memset(words, 0, sizeof(words));
    uint32_t n = blood_win_system_appearance(words, 10u);
    if (n == 0u) return 0;
    return (words[0] & BLOOD_WIN_APPEARANCE_REDUCE_MOTION) != 0u ? 1 : 0;
}

float idle_ui_client_width(uint64_t ui_host) {
    HWND hwnd = (HWND)blood_win_hwnd_for_host(ui_host);
    if (!hwnd) return 0.0f;
    RECT rc;
    if (!GetClientRect(hwnd, &rc)) return 0.0f;
    UINT dpi = 96;
    HMODULE u32 = GetModuleHandleW(L"user32.dll");
    if (u32) {
        typedef UINT (WINAPI *GetDpiForWindowFn)(HWND);
        GetDpiForWindowFn fn = (GetDpiForWindowFn)(void *)GetProcAddress(u32, "GetDpiForWindow");
        if (fn) {
            UINT d = fn(hwnd);
            if (d >= 48) dpi = d;
        }
    }
    return (float)(rc.right - rc.left) * 96.0f / (float)dpi;
}

// Modifier-aware key capture for Settings -> Hex hotkey (supports Left/Right Alt/Ctrl/Shift + combos).
static int g_hk_active = 0;
static int g_hk_saw_key = 0;
static uint32_t g_hk_pending_mod_vk = 0;
static uint8_t g_hk_init_down[256];

static int hk_is_mod_vk(uint32_t vk) {
    return vk == VK_LCONTROL || vk == VK_RCONTROL ||
           vk == VK_LMENU || vk == VK_RMENU ||
           vk == VK_LSHIFT || vk == VK_RSHIFT ||
           vk == VK_LWIN || vk == VK_RWIN ||
           vk == VK_CONTROL || vk == VK_MENU || vk == VK_SHIFT;
}

void idle_ui_begin_hotkey_capture(void) {
    g_hk_active = 1;
    g_hk_saw_key = 0;
    g_hk_pending_mod_vk = 0;
    for (int vk = 0; vk < 256; vk++) {
        g_hk_init_down[vk] = (GetAsyncKeyState(vk) & 0x8000) ? 1 : 0;
    }
}

void idle_ui_cancel_hotkey_capture(void) {
    g_hk_active = 0;
    g_hk_saw_key = 0;
    g_hk_pending_mod_vk = 0;
}

// Returns 0=still capturing, 1=captured (*out_mods, *out_vk), 2=cancelled (Escape).
int32_t idle_ui_poll_hotkey_capture(int32_t *out_mods, int32_t *out_vk) {
    if (out_mods) *out_mods = 0;
    if (out_vk) *out_vk = 0;
    if (!g_hk_active) return 0;

    // Wait until keys initially held down (if any) are released before ignoring resets.
    for (int vk = 0; vk < 256; vk++) {
        if (g_hk_init_down[vk] && !(GetAsyncKeyState(vk) & 0x8000)) {
            g_hk_init_down[vk] = 0;
        }
    }

    int esc_down = (GetAsyncKeyState(VK_ESCAPE) & 0x8000) != 0;
    if (esc_down && !g_hk_init_down[VK_ESCAPE]) {
        idle_ui_cancel_hotkey_capture();
        return 2;
    }

    const uint32_t mod_vks[6] = { VK_LMENU, VK_RMENU, VK_LCONTROL, VK_RCONTROL, VK_LSHIFT, VK_RSHIFT };
    int any_mod_down = 0;
    for (int i = 0; i < 6; i++) {
        uint32_t mv = mod_vks[i];
        int down = (GetAsyncKeyState((int)mv) & 0x8000) != 0;
        if (down && !g_hk_init_down[mv]) {
            any_mod_down = 1;
            g_hk_saw_key = 1;
            g_hk_pending_mod_vk = mv;
        }
    }

    uint32_t mods = 0;
    if ((GetAsyncKeyState(VK_LCONTROL) & 0x8000) || (GetAsyncKeyState(VK_RCONTROL) & 0x8000)) mods |= 1u;
    if ((GetAsyncKeyState(VK_LMENU) & 0x8000) || (GetAsyncKeyState(VK_RMENU) & 0x8000)) mods |= 2u;
    if ((GetAsyncKeyState(VK_LSHIFT) & 0x8000) || (GetAsyncKeyState(VK_RSHIFT) & 0x8000)) mods |= 4u;
    if ((GetAsyncKeyState(VK_LWIN) & 0x8000) || (GetAsyncKeyState(VK_RWIN) & 0x8000)) mods |= 8u;

    for (uint32_t vk = 0x08u; vk <= 0xFEu; vk++) {
        if (vk == VK_ESCAPE || hk_is_mod_vk(vk)) continue;
        // Skip mouse button virtual keys (0x01..0x06 already below 0x08) and lock toggles if unused.
        int down = (GetAsyncKeyState((int)vk) & 0x8000) != 0;
        if (down && !g_hk_init_down[vk]) {
            int ok = (vk >= 0x70u && vk <= 0x7Bu) ||
                     (vk >= 'A' && vk <= 'Z') ||
                     (vk >= '0' && vk <= '9') ||
                     vk == VK_SPACE || vk == VK_RETURN || vk == VK_TAB || vk == VK_CAPITAL;
            if (ok) {
                idle_ui_cancel_hotkey_capture();
                if (out_mods) *out_mods = (int32_t)mods;
                if (out_vk) *out_vk = (int32_t)vk;
                return 1;
            }
        }
    }

    // Modifier-only shortcut commits when released (matches Blood Hex behavior).
    if (g_hk_saw_key && g_hk_pending_mod_vk != 0 && !any_mod_down) {
        uint32_t mv = g_hk_pending_mod_vk;
        idle_ui_cancel_hotkey_capture();
        if (out_mods) *out_mods = 0;
        if (out_vk) *out_vk = (int32_t)mv;
        return 1;
    }

    return 0;
}

// Writes a multi-size RGBA BMP-in-ICO file (16, 32, 48, 256) for Start Menu / desktop shortcuts.
int32_t idle_ui_write_ico(const uint8_t *path, size_t path_len) {
    wchar_t *wpath = utf8_to_wide_dup(path, path_len);
    if (!wpath || !wpath[0]) { free(wpath); return -1; }

    FILE *fp = NULL;
    if (_wfopen_s(&fp, wpath, L"wb") != 0 || !fp) {
        free(wpath);
        return -1;
    }
    free(wpath);

    const int sizes[4] = { 16, 32, 48, 256 };
    const uint16_t count = 4;

    uint32_t img_sizes[4];
    uint32_t offsets[4];
    uint32_t cur_off = 6u + 16u * count;
    for (int i = 0; i < 4; i++) {
        uint32_t s = (uint32_t)sizes[i];
        uint32_t xor_bytes = s * s * 4u;
        uint32_t and_stride = ((s + 31u) / 32u) * 4u;
        uint32_t and_bytes = and_stride * s;
        img_sizes[i] = 40u + xor_bytes + and_bytes;
        offsets[i] = cur_off;
        cur_off += img_sizes[i];
    }

    uint8_t header[6] = { 0, 0, 1, 0, (uint8_t)count, 0 };
    fwrite(header, 1, sizeof(header), fp);

    for (int i = 0; i < 4; i++) {
        uint8_t entry[16];
        memset(entry, 0, sizeof(entry));
        entry[0] = sizes[i] >= 256 ? 0 : (uint8_t)sizes[i];
        entry[1] = sizes[i] >= 256 ? 0 : (uint8_t)sizes[i];
        entry[4] = 1; entry[5] = 0; // planes
        entry[6] = 32; entry[7] = 0; // bpp
        memcpy(entry + 8, &img_sizes[i], 4);
        memcpy(entry + 12, &offsets[i], 4);
        fwrite(entry, 1, sizeof(entry), fp);
    }

    for (int i = 0; i < 4; i++) {
        int s = sizes[i];
        BITMAPINFOHEADER bih;
        memset(&bih, 0, sizeof(bih));
        bih.biSize = sizeof(bih);
        bih.biWidth = s;
        bih.biHeight = s * 2; // XOR + AND height
        bih.biPlanes = 1;
        bih.biBitCount = 32;
        bih.biCompression = BI_RGB;
        fwrite(&bih, 1, sizeof(bih), fp);

        size_t px_bytes = (size_t)s * (size_t)s * 4u;
        uint8_t *top_down = (uint8_t *)malloc(px_bytes);
        if (!top_down) { fclose(fp); return -1; }
        render_idle_icon_pixels(top_down, s, -1, 1);

        // ICO BMP pixels are bottom-up
        size_t row_bytes = (size_t)s * 4u;
        for (int y = s - 1; y >= 0; y--) {
            fwrite(top_down + (size_t)y * row_bytes, 1, row_bytes, fp);
        }
        free(top_down);

        uint32_t and_stride = (((uint32_t)s + 31u) / 32u) * 4u;
        size_t and_bytes = (size_t)and_stride * (size_t)s;
        uint8_t *mask = (uint8_t *)calloc(1, and_bytes);
        if (mask) {
            fwrite(mask, 1, and_bytes, fp);
            free(mask);
        }
    }

    fclose(fp);
    return 0;
}

// Pure Win32 IShellLinkW + IPersistFile shortcut creator (Start Menu install, zero PowerShell).
int32_t idle_ui_create_lnk(
    const uint8_t *lnk_path, size_t lnk_len,
    const uint8_t *target, size_t target_len,
    const uint8_t *args, size_t args_len,
    const uint8_t *cwd, size_t cwd_len,
    const uint8_t *icon_path, size_t icon_len,
    const uint8_t *desc, size_t desc_len
) {
    HRESULT co_hr = CoInitializeEx(NULL, COINIT_APARTMENTTHREADED);
    int did_init = SUCCEEDED(co_hr);

    wchar_t *wlnk = utf8_to_wide_dup(lnk_path, lnk_len);
    wchar_t *wtgt = utf8_to_wide_dup(target, target_len);
    wchar_t *wargs = utf8_to_wide_dup(args, args_len);
    wchar_t *wcwd = utf8_to_wide_dup(cwd, cwd_len);
    wchar_t *wicon = utf8_to_wide_dup(icon_path, icon_len);
    wchar_t *wdesc = utf8_to_wide_dup(desc, desc_len);

    int32_t rc = -1;
    IShellLinkW *psl = NULL;
    HRESULT hr = CoCreateInstance(&CLSID_ShellLink, NULL, CLSCTX_INPROC_SERVER, &IID_IShellLinkW, (void **)&psl);
    if (SUCCEEDED(hr) && psl) {
        if (wtgt && wtgt[0]) IShellLinkW_SetPath(psl, wtgt);
        if (wargs) IShellLinkW_SetArguments(psl, wargs);
        if (wcwd && wcwd[0]) IShellLinkW_SetWorkingDirectory(psl, wcwd);
        if (wicon && wicon[0]) IShellLinkW_SetIconLocation(psl, wicon, 0);
        if (wdesc && wdesc[0]) IShellLinkW_SetDescription(psl, wdesc);

        IPersistFile *ppf = NULL;
        hr = IShellLinkW_QueryInterface(psl, &IID_IPersistFile, (void **)&ppf);
        if (SUCCEEDED(hr) && ppf) {
            if (wlnk && wlnk[0] && SUCCEEDED(IPersistFile_Save(ppf, wlnk, TRUE))) {
                SHChangeNotify(SHCNE_CREATE, SHCNF_PATHW, wlnk, NULL);
                SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, NULL, NULL);
                rc = 0;
            }
            IPersistFile_Release(ppf);
        }
        IShellLinkW_Release(psl);
    }

    free(wlnk);
    free(wtgt);
    free(wargs);
    free(wcwd);
    free(wicon);
    free(wdesc);
    if (did_init) CoUninitialize();
    return rc;
}
