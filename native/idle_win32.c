#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN

#include <windows.h>
#include <mmsystem.h>
#include <objbase.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <oleauto.h>
#include <exdisp.h>
#include <shldisp.h>
#include <shellapi.h>
#ifdef ShellExecute
#undef ShellExecute
#endif
#include <shlwapi.h>
#include <tlhelp32.h>
#include <sapi.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <ctype.h>

// -------- UTF-8 / UTF-16 helpers --------

static wchar_t *utf8_to_wide_dup(const uint8_t *s, size_t len) {
    if (!s || len == 0) {
        wchar_t *empty = (wchar_t *)calloc(1, sizeof(wchar_t));
        return empty;
    }
    int wlen = MultiByteToWideChar(CP_UTF8, 0, (const char *)s, (int)len, NULL, 0);
    if (wlen <= 0) {
        wchar_t *empty = (wchar_t *)calloc(1, sizeof(wchar_t));
        return empty;
    }
    wchar_t *wbuf = (wchar_t *)malloc((size_t)(wlen + 1) * sizeof(wchar_t));
    if (!wbuf) return NULL;
    MultiByteToWideChar(CP_UTF8, 0, (const char *)s, (int)len, wbuf, wlen);
    wbuf[wlen] = L'\0';
    return wbuf;
}

static int32_t wide_to_utf8_buf(const wchar_t *ws, uint8_t *out, size_t cap) {
    if (!ws || !out || cap == 0) return 0;
    int needed = WideCharToMultiByte(CP_UTF8, 0, ws, -1, NULL, 0, NULL, NULL);
    if (needed <= 1) return 0;
    size_t text_len = (size_t)(needed - 1);
    if (text_len > cap) {
        int written = WideCharToMultiByte(CP_UTF8, 0, ws, -1, (char *)out, (int)cap, NULL, NULL);
        return written > 0 ? (int32_t)(written - 1) : 0;
    }
    int written = WideCharToMultiByte(CP_UTF8, 0, ws, -1, (char *)out, (int)cap, NULL, NULL);
    return written > 0 ? (int32_t)(written - 1) : 0;
}

static void ascii_lower_copy(char *dst, const char *src, size_t dst_cap) {
    if (dst_cap == 0) return;
    size_t i = 0;
    while (src[i] && i + 1 < dst_cap) {
        dst[i] = (char)tolower((unsigned char)src[i]);
        i++;
    }
    dst[i] = '\0';
}

static char *utf8_to_cstr_lower_dup(const uint8_t *s, size_t len) {
    char *buf = (char *)malloc(len + 1);
    if (!buf) return NULL;
    for (size_t i = 0; i < len; i++) {
        buf[i] = (char)tolower((unsigned char)s[i]);
    }
    buf[len] = '\0';
    return buf;
}

static int ends_with_ci(const char *str, const char *suffix) {
    size_t slen = strlen(str);
    size_t xlen = strlen(suffix);
    if (slen < xlen) return 0;
    return strcmp(str + slen - xlen, suffix) == 0;
}

static int csv_contains_name(const char *csv_lower, const char *name_lower) {
    if (!csv_lower || !name_lower || !name_lower[0]) return 0;
    const char *p = csv_lower;
    size_t nlen = strlen(name_lower);
    while (*p) {
        while (*p == ' ' || *p == ',') p++;
        const char *start = p;
        while (*p && *p != ',') p++;
        const char *end = p;
        while (end > start && end[-1] == ' ') end--;
        size_t tok_len = (size_t)(end - start);
        if (tok_len == nlen && memcmp(start, name_lower, nlen) == 0) {
            return 1;
        }
    }
    return 0;
}

static int pipe_any_substr(const char *pipe_lower, const char *haystack_lower) {
    if (!pipe_lower || !pipe_lower[0] || !haystack_lower) return 0;
    const char *p = pipe_lower;
    while (*p) {
        const char *start = p;
        while (*p && *p != '|') p++;
        size_t tok_len = (size_t)(p - start);
        if (tok_len > 0 && tok_len < 512) {
            char tok[512];
            memcpy(tok, start, tok_len);
            tok[tok_len] = '\0';
            if (strstr(haystack_lower, tok) != NULL) {
                return 1;
            }
        }
        if (*p == '|') p++;
    }
    return 0;
}

// -------- Self Path & Time & Sleep --------

int32_t idle_self_exe_path(uint8_t *out, size_t cap) {
    wchar_t buf[2048];
    DWORD n = GetModuleFileNameW(NULL, buf, 2048);
    if (n == 0 || n >= 2048) return 0;
    return wide_to_utf8_buf(buf, out, cap);
}

void idle_sleep_ms(uint32_t ms) {
    Sleep((DWORD)ms);
}

uint64_t idle_now_ms(void) {
    return (uint64_t)GetTickCount64();
}

uint64_t idle_unix_ms(void) {
    FILETIME ft;
    GetSystemTimeAsFileTime(&ft);
    ULARGE_INTEGER uli;
    uli.LowPart = ft.dwLowDateTime;
    uli.HighPart = ft.dwHighDateTime;
    const uint64_t epoch_diff = 116444736000000000ULL;
    if (uli.QuadPart < epoch_diff) return 0;
    return (uli.QuadPart - epoch_diff) / 10000ULL;
}

uint64_t idle_boot_time_sec(void) {
    uint64_t now_s = idle_unix_ms() / 1000ULL;
    uint64_t up_s = GetTickCount64() / 1000ULL;
    return now_s > up_s ? (now_s - up_s) : 0;
}

// -------- Console Raw Mode / VT / Input --------

static DWORD g_orig_in_mode = 0;
static DWORD g_orig_out_mode = 0;
static int g_console_raw = 0;

void idle_console_init(void) {
    SetConsoleOutputCP(CP_UTF8);
    SetConsoleCP(CP_UTF8);
    HANDLE hout = GetStdHandle(STD_OUTPUT_HANDLE);
    if (hout != INVALID_HANDLE_VALUE && hout != NULL) {
        DWORD mode = 0;
        if (GetConsoleMode(hout, &mode)) {
            mode |= ENABLE_VIRTUAL_TERMINAL_PROCESSING | ENABLE_PROCESSED_OUTPUT;
            SetConsoleMode(hout, mode);
        }
    }
}

void idle_console_enter_raw(void) {
    idle_console_init();
    if (g_console_raw) return;
    HANDLE hin = GetStdHandle(STD_INPUT_HANDLE);
    HANDLE hout = GetStdHandle(STD_OUTPUT_HANDLE);
    if (hin != INVALID_HANDLE_VALUE && hin != NULL) {
        GetConsoleMode(hin, &g_orig_in_mode);
        DWORD new_in = g_orig_in_mode;
        new_in &= ~(ENABLE_LINE_INPUT | ENABLE_ECHO_INPUT | ENABLE_PROCESSED_INPUT | ENABLE_QUICK_EDIT_MODE);
        new_in |= ENABLE_EXTENDED_FLAGS | ENABLE_WINDOW_INPUT;
        SetConsoleMode(hin, new_in);
    }
    if (hout != INVALID_HANDLE_VALUE && hout != NULL) {
        GetConsoleMode(hout, &g_orig_out_mode);
        DWORD new_out = g_orig_out_mode | ENABLE_VIRTUAL_TERMINAL_PROCESSING | ENABLE_PROCESSED_OUTPUT;
        SetConsoleMode(hout, new_out);
        const char *enter = "\x1b[?1049h\x1b[?25l\x1b[2J\x1b[H";
        DWORD written = 0;
        WriteFile(hout, enter, (DWORD)strlen(enter), &written, NULL);
    }
    g_console_raw = 1;
}

void idle_console_leave_raw(void) {
    if (!g_console_raw) return;
    HANDLE hin = GetStdHandle(STD_INPUT_HANDLE);
    HANDLE hout = GetStdHandle(STD_OUTPUT_HANDLE);
    if (hout != INVALID_HANDLE_VALUE && hout != NULL) {
        const char *leave = "\x1b[0m\x1b[?25h\x1b[?1049l";
        DWORD written = 0;
        WriteFile(hout, leave, (DWORD)strlen(leave), &written, NULL);
        SetConsoleMode(hout, g_orig_out_mode);
    }
    if (hin != INVALID_HANDLE_VALUE && hin != NULL) {
        SetConsoleMode(hin, g_orig_in_mode);
    }
    g_console_raw = 0;
}

void idle_console_size(int32_t *out_cols, int32_t *out_rows) {
    int32_t cols = 100;
    int32_t rows = 30;
    HANDLE hout = GetStdHandle(STD_OUTPUT_HANDLE);
    if (hout != INVALID_HANDLE_VALUE && hout != NULL) {
        CONSOLE_SCREEN_BUFFER_INFO info;
        if (GetConsoleScreenBufferInfo(hout, &info)) {
            int32_t w = (int32_t)(info.srWindow.Right - info.srWindow.Left + 1);
            int32_t h = (int32_t)(info.srWindow.Bottom - info.srWindow.Top + 1);
            if (w >= 20) cols = w;
            if (h >= 10) rows = h;
        }
    }
    if (out_cols) *out_cols = cols;
    if (out_rows) *out_rows = rows;
}

void idle_console_write(const uint8_t *buf, size_t len) {
    if (!buf || len == 0) return;
    HANDLE hout = GetStdHandle(STD_OUTPUT_HANDLE);
    if (hout == INVALID_HANDLE_VALUE || hout == NULL) return;
    size_t offset = 0;
    while (offset < len) {
        DWORD chunk = (len - offset) > 65536 ? 65536 : (DWORD)(len - offset);
        DWORD written = 0;
        if (!WriteFile(hout, buf + offset, chunk, &written, NULL) || written == 0) break;
        offset += written;
    }
}

int32_t idle_console_poll_key(void) {
    HANDLE hin = GetStdHandle(STD_INPUT_HANDLE);
    if (hin == INVALID_HANDLE_VALUE || hin == NULL) return 0;

    while (1) {
        DWORD avail = 0;
        if (!GetNumberOfConsoleInputEvents(hin, &avail) || avail == 0) {
            return 0;
        }
        INPUT_RECORD rec;
        DWORD read_count = 0;
        if (!ReadConsoleInputW(hin, &rec, 1, &read_count) || read_count == 0) {
            return 0;
        }
        if (rec.EventType != KEY_EVENT || !rec.Event.KeyEvent.bKeyDown) {
            continue;
        }
        WORD vk = rec.Event.KeyEvent.wVirtualKeyCode;
        WCHAR ch = rec.Event.KeyEvent.uChar.UnicodeChar;
        DWORD mods = rec.Event.KeyEvent.dwControlKeyState;

        if ((mods & (LEFT_CTRL_PRESSED | RIGHT_CTRL_PRESSED)) && (vk == 'C' || ch == 3)) {
            return 3;
        }
        switch (vk) {
            case VK_UP: return 1001;
            case VK_DOWN: return 1002;
            case VK_PRIOR: return 1003;
            case VK_NEXT: return 1004;
            case VK_HOME: return 1005;
            case VK_END: return 1006;
            case VK_LEFT: return 1007;
            case VK_RIGHT: return 1008;
            case VK_ESCAPE: return 27;
            case VK_RETURN: return 13;
            case VK_TAB: return 9;
            case VK_SPACE: return 32;
            default: break;
        }
        if (ch >= 1 && ch < 128) {
            return (int32_t)ch;
        }
    }
}

// -------- WinMM Audio Input & Output --------

#define IDLE_NUM_AUDIO_BUFS 4

typedef struct {
    HWAVEIN hwi;
    HANDLE event;
    WAVEHDR hdrs[IDLE_NUM_AUDIO_BUFS];
    int16_t *bufs[IDLE_NUM_AUDIO_BUFS];
    int32_t chunk_frames;
    int32_t next_idx;
    int closed;
} IdleAudioIn;

int32_t idle_audio_in_count(void) {
    return (int32_t)waveInGetNumDevs();
}

int32_t idle_audio_in_name(int32_t idx, uint8_t *out, size_t cap) {
    if (idx < 0) {
        const char *m = "Default Input";
        size_t n = strlen(m);
        if (n > cap) n = cap;
        memcpy(out, m, n);
        return (int32_t)n;
    }
    WAVEINCAPSW caps;
    memset(&caps, 0, sizeof(caps));
    if (waveInGetDevCapsW((UINT_PTR)(UINT)idx, &caps, sizeof(caps)) != MMSYSERR_NOERROR) {
        return -1;
    }
    return wide_to_utf8_buf(caps.szPname, out, cap);
}

int32_t idle_audio_in_default_index(void) {
    UINT count = waveInGetNumDevs();
    if (count == 0) return -1;
    return 0;
}

uint64_t idle_audio_in_open(int32_t dev_idx, int32_t sample_rate, int32_t chunk_frames) {
    if (sample_rate <= 0 || chunk_frames <= 0) return 0;
    IdleAudioIn *st = (IdleAudioIn *)calloc(1, sizeof(IdleAudioIn));
    if (!st) return 0;
    st->chunk_frames = chunk_frames;
    st->event = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (!st->event) {
        free(st);
        return 0;
    }

    WAVEFORMATEX wfx;
    memset(&wfx, 0, sizeof(wfx));
    wfx.wFormatTag = WAVE_FORMAT_PCM;
    wfx.nChannels = 1;
    wfx.nSamplesPerSec = (DWORD)sample_rate;
    wfx.wBitsPerSample = 16;
    wfx.nBlockAlign = (WORD)(wfx.nChannels * (wfx.wBitsPerSample / 8));
    wfx.nAvgBytesPerSec = wfx.nSamplesPerSec * wfx.nBlockAlign;

    UINT dev_id = (dev_idx < 0) ? WAVE_MAPPER : (UINT)dev_idx;
    MMRESULT res = waveInOpen(&st->hwi, dev_id, &wfx, (DWORD_PTR)st->event, 0, CALLBACK_EVENT);
    if (res != MMSYSERR_NOERROR) {
        CloseHandle(st->event);
        free(st);
        return 0;
    }

    size_t buf_bytes = (size_t)chunk_frames * sizeof(int16_t);
    for (int i = 0; i < IDLE_NUM_AUDIO_BUFS; i++) {
        st->bufs[i] = (int16_t *)calloc((size_t)chunk_frames, sizeof(int16_t));
        if (!st->bufs[i]) {
            waveInClose(st->hwi);
            for (int j = 0; j < i; j++) free(st->bufs[j]);
            CloseHandle(st->event);
            free(st);
            return 0;
        }
        st->hdrs[i].lpData = (LPSTR)st->bufs[i];
        st->hdrs[i].dwBufferLength = (DWORD)buf_bytes;
        if (waveInPrepareHeader(st->hwi, &st->hdrs[i], sizeof(WAVEHDR)) != MMSYSERR_NOERROR ||
            waveInAddBuffer(st->hwi, &st->hdrs[i], sizeof(WAVEHDR)) != MMSYSERR_NOERROR) {
            waveInReset(st->hwi);
            for (int j = 0; j <= i; j++) {
                waveInUnprepareHeader(st->hwi, &st->hdrs[j], sizeof(WAVEHDR));
                free(st->bufs[j]);
            }
            waveInClose(st->hwi);
            CloseHandle(st->event);
            free(st);
            return 0;
        }
    }

    if (waveInStart(st->hwi) != MMSYSERR_NOERROR) {
        waveInReset(st->hwi);
        for (int i = 0; i < IDLE_NUM_AUDIO_BUFS; i++) {
            waveInUnprepareHeader(st->hwi, &st->hdrs[i], sizeof(WAVEHDR));
            free(st->bufs[i]);
        }
        waveInClose(st->hwi);
        CloseHandle(st->event);
        free(st);
        return 0;
    }

    return (uint64_t)(uintptr_t)st;
}

int32_t idle_audio_in_read(uint64_t handle, float *out_samples, size_t max_frames) {
    if (!handle || !out_samples || max_frames == 0) return -1;
    IdleAudioIn *st = (IdleAudioIn *)(uintptr_t)handle;
    if (st->closed || !st->hwi) return -1;

    WAVEHDR *hdr = &st->hdrs[st->next_idx];
    if ((hdr->dwFlags & WHDR_DONE) == 0) {
        return 0;
    }
    int32_t frames = (int32_t)(hdr->dwBytesRecorded / sizeof(int16_t));
    if (frames > (int32_t)max_frames) frames = (int32_t)max_frames;
    int16_t *pcm = st->bufs[st->next_idx];
    for (int32_t i = 0; i < frames; i++) {
        out_samples[i] = (float)pcm[i] / 32768.0f;
    }

    hdr->dwFlags &= ~WHDR_DONE;
    hdr->dwBytesRecorded = 0;
    MMRESULT res = waveInAddBuffer(st->hwi, hdr, sizeof(WAVEHDR));
    if (res != MMSYSERR_NOERROR) {
        return -1;
    }
    st->next_idx = (st->next_idx + 1) % IDLE_NUM_AUDIO_BUFS;
    return frames;
}

void idle_audio_in_close(uint64_t handle) {
    if (!handle) return;
    IdleAudioIn *st = (IdleAudioIn *)(uintptr_t)handle;
    st->closed = 1;
    if (st->hwi) {
        waveInStop(st->hwi);
        waveInReset(st->hwi);
        for (int i = 0; i < IDLE_NUM_AUDIO_BUFS; i++) {
            waveInUnprepareHeader(st->hwi, &st->hdrs[i], sizeof(WAVEHDR));
            free(st->bufs[i]);
            st->bufs[i] = NULL;
        }
        waveInClose(st->hwi);
        st->hwi = NULL;
    }
    if (st->event) {
        CloseHandle(st->event);
        st->event = NULL;
    }
    free(st);
}

typedef struct {
    int16_t *pcm;
    size_t count;
    int32_t sample_rate;
} SfxPlayArgs;

static DWORD WINAPI sfx_thread(LPVOID param) {
    SfxPlayArgs *args = (SfxPlayArgs *)param;
    WAVEFORMATEX wfx;
    memset(&wfx, 0, sizeof(wfx));
    wfx.wFormatTag = WAVE_FORMAT_PCM;
    wfx.nChannels = 1;
    wfx.nSamplesPerSec = (DWORD)args->sample_rate;
    wfx.wBitsPerSample = 16;
    wfx.nBlockAlign = 2;
    wfx.nAvgBytesPerSec = wfx.nSamplesPerSec * 2;

    HANDLE ev = CreateEventW(NULL, FALSE, FALSE, NULL);
    HWAVEOUT hwo = NULL;
    if (ev && waveOutOpen(&hwo, WAVE_MAPPER, &wfx, (DWORD_PTR)ev, 0, CALLBACK_EVENT) == MMSYSERR_NOERROR) {
        WAVEHDR hdr;
        memset(&hdr, 0, sizeof(hdr));
        hdr.lpData = (LPSTR)args->pcm;
        hdr.dwBufferLength = (DWORD)(args->count * sizeof(int16_t));
        if (waveOutPrepareHeader(hwo, &hdr, sizeof(hdr)) == MMSYSERR_NOERROR) {
            if (waveOutWrite(hwo, &hdr, sizeof(hdr)) == MMSYSERR_NOERROR) {
                while ((hdr.dwFlags & WHDR_DONE) == 0) {
                    WaitForSingleObject(ev, 100);
                }
            }
            waveOutUnprepareHeader(hwo, &hdr, sizeof(hdr));
        }
        waveOutClose(hwo);
    }
    if (ev) CloseHandle(ev);
    free(args->pcm);
    free(args);
    return 0;
}

int32_t idle_audio_play_f32(const float *samples, size_t count, int32_t sample_rate) {
    if (!samples || count == 0 || sample_rate <= 0) return -1;
    SfxPlayArgs *args = (SfxPlayArgs *)malloc(sizeof(SfxPlayArgs));
    if (!args) return -1;
    args->pcm = (int16_t *)malloc(count * sizeof(int16_t));
    if (!args->pcm) {
        free(args);
        return -1;
    }
    for (size_t i = 0; i < count; i++) {
        float v = samples[i];
        if (v > 1.0f) v = 1.0f;
        if (v < -1.0f) v = -1.0f;
        args->pcm[i] = (int16_t)(v * 32767.0f);
    }
    args->count = count;
    args->sample_rate = sample_rate;
    HANDLE th = CreateThread(NULL, 0, sfx_thread, args, 0, NULL);
    if (!th) {
        free(args->pcm);
        free(args);
        return -1;
    }
    CloseHandle(th);
    return 0;
}

// -------- COM Shortcuts (.lnk) --------

static __declspec(thread) int g_com_initialized = 0;

static int ensure_com_thread(void) {
    if (g_com_initialized) return 1;
    HRESULT hr = CoInitializeEx(NULL, COINIT_APARTMENTTHREADED);
    if (hr == S_OK || hr == S_FALSE || hr == RPC_E_CHANGED_MODE) {
        g_com_initialized = 1;
        return 1;
    }
    return 0;
}

static int ensure_com(int *did_init) {
    HRESULT hr = CoInitializeEx(NULL, COINIT_APARTMENTTHREADED);
    if (hr == S_OK || hr == S_FALSE) {
        *did_init = 1;
        return 1;
    }
    if (hr == RPC_E_CHANGED_MODE) {
        *did_init = 0;
        return 1;
    }
    *did_init = 0;
    return 0;
}

int32_t idle_lnk_resolve(
    const uint8_t *lnk_path, size_t lnk_len,
    uint8_t *target_out, size_t target_cap, int32_t *target_len,
    uint8_t *args_out, size_t args_cap, int32_t *args_len,
    uint8_t *cwd_out, size_t cwd_cap, int32_t *cwd_len
) {
    if (target_len) *target_len = 0;
    if (args_len) *args_len = 0;
    if (cwd_len) *cwd_len = 0;

    if (!ensure_com_thread()) return -1;

    wchar_t *wpath = utf8_to_wide_dup(lnk_path, lnk_len);
    if (!wpath) return -1;

    IShellLinkW *psl = NULL;
    HRESULT hr = CoCreateInstance(&CLSID_ShellLink, NULL, CLSCTX_INPROC_SERVER, &IID_IShellLinkW, (void **)&psl);
    int32_t rc = -1;
    if (SUCCEEDED(hr) && psl) {
        IPersistFile *ppf = NULL;
        hr = IShellLinkW_QueryInterface(psl, &IID_IPersistFile, (void **)&ppf);
        if (SUCCEEDED(hr) && ppf) {
            hr = IPersistFile_Load(ppf, wpath, STGM_READ);
            if (SUCCEEDED(hr)) {
                wchar_t buf[2048];
                buf[0] = L'\0';
                if (SUCCEEDED(IShellLinkW_GetPath(psl, buf, 2048, NULL, SLGP_RAWPATH))) {
                    if (target_len) *target_len = wide_to_utf8_buf(buf, target_out, target_cap);
                }
                buf[0] = L'\0';
                if (SUCCEEDED(IShellLinkW_GetArguments(psl, buf, 2048))) {
                    if (args_len) *args_len = wide_to_utf8_buf(buf, args_out, args_cap);
                }
                buf[0] = L'\0';
                if (SUCCEEDED(IShellLinkW_GetWorkingDirectory(psl, buf, 2048))) {
                    if (cwd_len) *cwd_len = wide_to_utf8_buf(buf, cwd_out, cwd_cap);
                }
                rc = 0;
            }
            IPersistFile_Release(ppf);
        }
        IShellLinkW_Release(psl);
    }

    free(wpath);
    return rc;
}

int32_t idle_lnk_create(
    const uint8_t *lnk_path, size_t lnk_len,
    const uint8_t *target, size_t target_len,
    const uint8_t *args, size_t args_len,
    const uint8_t *cwd, size_t cwd_len,
    const uint8_t *desc, size_t desc_len
) {
    int did_init = 0;
    if (!ensure_com(&did_init)) return -1;

    wchar_t *wlnk = utf8_to_wide_dup(lnk_path, lnk_len);
    wchar_t *wtgt = utf8_to_wide_dup(target, target_len);
    wchar_t *wargs = utf8_to_wide_dup(args, args_len);
    wchar_t *wcwd = utf8_to_wide_dup(cwd, cwd_len);
    wchar_t *wdesc = utf8_to_wide_dup(desc, desc_len);

    int32_t rc = -1;
    if (wlnk && wtgt && wargs && wcwd && wdesc) {
        IShellLinkW *psl = NULL;
        HRESULT hr = CoCreateInstance(&CLSID_ShellLink, NULL, CLSCTX_INPROC_SERVER, &IID_IShellLinkW, (void **)&psl);
        if (SUCCEEDED(hr) && psl) {
            IShellLinkW_SetPath(psl, wtgt);
            if (args_len > 0) IShellLinkW_SetArguments(psl, wargs);
            if (cwd_len > 0) IShellLinkW_SetWorkingDirectory(psl, wcwd);
            if (desc_len > 0) IShellLinkW_SetDescription(psl, wdesc);
            IPersistFile *ppf = NULL;
            hr = IShellLinkW_QueryInterface(psl, &IID_IPersistFile, (void **)&ppf);
            if (SUCCEEDED(hr) && ppf) {
                hr = IPersistFile_Save(ppf, wlnk, TRUE);
                if (SUCCEEDED(hr)) rc = 0;
                IPersistFile_Release(ppf);
            }
            IShellLinkW_Release(psl);
        }
    }

    free(wlnk);
    free(wtgt);
    free(wargs);
    free(wcwd);
    free(wdesc);
    if (did_init) CoUninitialize();
    return rc;
}

// -------- Registry & PATH --------

int32_t idle_reg_app_path(const uint8_t *name, size_t name_len, uint8_t *out, size_t cap) {
    wchar_t *wname = utf8_to_wide_dup(name, name_len);
    if (!wname) return 0;

    wchar_t subkey[512];
    HKEY roots[2] = { HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE };
    int32_t result = 0;

    for (int r = 0; r < 2 && result == 0; r++) {
        _snwprintf_s(subkey, 512, _TRUNCATE, L"Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\%s", wname);
        HKEY hkey = NULL;
        if (RegOpenKeyExW(roots[r], subkey, 0, KEY_READ, &hkey) == ERROR_SUCCESS) {
            wchar_t val[2048];
            DWORD val_bytes = sizeof(val);
            DWORD type = 0;
            if (RegQueryValueExW(hkey, NULL, NULL, &type, (LPBYTE)val, &val_bytes) == ERROR_SUCCESS &&
                (type == REG_SZ || type == REG_EXPAND_SZ)) {
                val[2047] = L'\0';
                wchar_t *clean = val;
                size_t len = wcslen(clean);
                if (len >= 2 && clean[0] == L'"' && clean[len - 1] == L'"') {
                    clean[len - 1] = L'\0';
                    clean++;
                }
                result = wide_to_utf8_buf(clean, out, cap);
            }
            RegCloseKey(hkey);
        }
    }
    free(wname);
    return result;
}

int32_t idle_env_get_user_path(uint8_t *out, size_t cap) {
    HKEY hkey = NULL;
    if (RegOpenKeyExW(HKEY_CURRENT_USER, L"Environment", 0, KEY_READ, &hkey) != ERROR_SUCCESS) {
        return 0;
    }
    wchar_t *buf = (wchar_t *)calloc(16384, sizeof(wchar_t));
    if (!buf) {
        RegCloseKey(hkey);
        return 0;
    }
    DWORD bytes = 16383 * sizeof(wchar_t);
    DWORD type = 0;
    int32_t len = 0;
    if (RegQueryValueExW(hkey, L"Path", NULL, &type, (LPBYTE)buf, &bytes) == ERROR_SUCCESS &&
        (type == REG_SZ || type == REG_EXPAND_SZ)) {
        len = wide_to_utf8_buf(buf, out, cap);
    }
    free(buf);
    RegCloseKey(hkey);
    return len;
}

int32_t idle_env_set_user_path(const uint8_t *val, size_t val_len) {
    wchar_t *wval = utf8_to_wide_dup(val, val_len);
    if (!wval) return -1;
    HKEY hkey = NULL;
    if (RegOpenKeyExW(HKEY_CURRENT_USER, L"Environment", 0, KEY_SET_VALUE, &hkey) != ERROR_SUCCESS) {
        free(wval);
        return -1;
    }
    DWORD bytes = (DWORD)((wcslen(wval) + 1) * sizeof(wchar_t));
    LSTATUS st = RegSetValueExW(hkey, L"Path", 0, REG_EXPAND_SZ, (const BYTE *)wval, bytes);
    RegCloseKey(hkey);
    free(wval);
    if (st != ERROR_SUCCESS) return -1;
    DWORD_PTR dummy = 0;
    SendMessageTimeoutW(HWND_BROADCAST, WM_SETTINGCHANGE, 0, (LPARAM)L"Environment", SMTO_ABORTIFHUNG, 500, &dummy);
    return 0;
}

int32_t idle_reg_get_run_value(const uint8_t *name, size_t name_len, uint8_t *out, size_t cap) {
    wchar_t *wname = utf8_to_wide_dup(name, name_len);
    if (!wname) return 0;
    HKEY hkey = NULL;
    int32_t len = 0;
    if (RegOpenKeyExW(HKEY_CURRENT_USER, L"Software\\Microsoft\\Windows\\CurrentVersion\\Run", 0, KEY_READ, &hkey) == ERROR_SUCCESS) {
        wchar_t val[4096];
        DWORD bytes = sizeof(val) - sizeof(wchar_t);
        DWORD type = 0;
        if (RegQueryValueExW(hkey, wname, NULL, &type, (LPBYTE)val, &bytes) == ERROR_SUCCESS &&
            (type == REG_SZ || type == REG_EXPAND_SZ)) {
            val[bytes / sizeof(wchar_t)] = L'\0';
            len = wide_to_utf8_buf(val, out, cap);
        }
        RegCloseKey(hkey);
    }
    free(wname);
    return len;
}

int32_t idle_reg_set_run_value(const uint8_t *name, size_t name_len, const uint8_t *val, size_t val_len) {
    wchar_t *wname = utf8_to_wide_dup(name, name_len);
    wchar_t *wval = utf8_to_wide_dup(val, val_len);
    if (!wname || !wval) {
        free(wname);
        free(wval);
        return -1;
    }
    HKEY hkey = NULL;
    LSTATUS st = RegCreateKeyExW(
        HKEY_CURRENT_USER,
        L"Software\\Microsoft\\Windows\\CurrentVersion\\Run",
        0, NULL, 0, KEY_SET_VALUE, NULL, &hkey, NULL
    );
    if (st == ERROR_SUCCESS && hkey) {
        DWORD bytes = (DWORD)((wcslen(wval) + 1) * sizeof(wchar_t));
        st = RegSetValueExW(hkey, wname, 0, REG_SZ, (const BYTE *)wval, bytes);
        RegCloseKey(hkey);
    }
    free(wname);
    free(wval);
    return (st == ERROR_SUCCESS) ? 0 : -1;
}

int32_t idle_reg_del_run_value(const uint8_t *name, size_t name_len) {
    wchar_t *wname = utf8_to_wide_dup(name, name_len);
    if (!wname) return -1;
    HKEY hkey = NULL;
    int32_t rc = 0;
    if (RegOpenKeyExW(HKEY_CURRENT_USER, L"Software\\Microsoft\\Windows\\CurrentVersion\\Run", 0, KEY_SET_VALUE, &hkey) == ERROR_SUCCESS) {
        LSTATUS st = RegDeleteValueW(hkey, wname);
        if (st != ERROR_SUCCESS && st != ERROR_FILE_NOT_FOUND) {
            rc = -1;
        }
        RegCloseKey(hkey);
    }
    free(wname);
    return rc;
}

int32_t idle_find_in_path(const uint8_t *name, size_t name_len, uint8_t *out, size_t cap) {
    wchar_t *wname = utf8_to_wide_dup(name, name_len);
    if (!wname) return 0;
    wchar_t found[2048];
    DWORD n = SearchPathW(NULL, wname, L".exe", 2048, found, NULL);
    int32_t len = 0;
    if (n > 0 && n < 2048) {
        len = wide_to_utf8_buf(found, out, cap);
    }
    free(wname);
    return len;
}

// -------- Process Inspection & PEB Command Line --------

typedef struct {
    PVOID Reserved1;
    PVOID PebBaseAddress;
    PVOID Reserved2[2];
    ULONG_PTR UniqueProcessId;
    PVOID Reserved3;
} IDLE_PBI;

typedef LONG (WINAPI *PFN_NtQueryInformationProcess)(
    HANDLE ProcessHandle,
    ULONG ProcessInformationClass,
    PVOID ProcessInformation,
    ULONG ProcessInformationLength,
    PULONG ReturnLength
);

typedef struct {
    USHORT Length;
    USHORT MaximumLength;
    PWSTR Buffer;
} IDLE_UNICODE_STRING;

static int read_process_cmdline_utf8(DWORD pid, char *out, size_t cap) {
    if (cap == 0) return 0;
    out[0] = '\0';
    static PFN_NtQueryInformationProcess fn = NULL;
    static int resolved = 0;
    if (!resolved) {
        resolved = 1;
        HMODULE ntdll = GetModuleHandleW(L"ntdll.dll");
        if (ntdll) {
            fn = (PFN_NtQueryInformationProcess)(void *)GetProcAddress(ntdll, "NtQueryInformationProcess");
        }
    }
    if (!fn) return 0;

    HANDLE hproc = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, FALSE, pid);
    if (!hproc) return 0;

    IDLE_PBI pbi;
    memset(&pbi, 0, sizeof(pbi));
    ULONG ret_len = 0;
    int ok = 0;
    if (fn(hproc, 0, &pbi, sizeof(pbi), &ret_len) == 0 && pbi.PebBaseAddress) {
        PVOID proc_params = NULL;
        SIZE_T br = 0;
        // x64 PEB offset 0x20 = ProcessParameters
        if (ReadProcessMemory(hproc, (BYTE *)pbi.PebBaseAddress + 0x20, &proc_params, sizeof(proc_params), &br) && proc_params) {
            IDLE_UNICODE_STRING cmd;
            memset(&cmd, 0, sizeof(cmd));
            // x64 RTL_USER_PROCESS_PARAMETERS offset 0x70 = CommandLine
            if (ReadProcessMemory(hproc, (BYTE *)proc_params + 0x70, &cmd, sizeof(cmd), &br) && cmd.Buffer && cmd.Length > 0) {
                size_t bytes_to_read = cmd.Length;
                if (bytes_to_read > 8190) bytes_to_read = 8190;
                wchar_t *wbuf = (wchar_t *)calloc(bytes_to_read / 2 + 2, sizeof(wchar_t));
                if (wbuf) {
                    if (ReadProcessMemory(hproc, cmd.Buffer, wbuf, bytes_to_read, &br)) {
                        wbuf[bytes_to_read / 2] = L'\0';
                        wide_to_utf8_buf(wbuf, (uint8_t *)out, cap);
                        ok = 1;
                    }
                    free(wbuf);
                }
            }
        }
    }
    CloseHandle(hproc);
    return ok;
}

static void get_exe_basename_lower(DWORD pid, const wchar_t *fallback_name, char *out, size_t cap) {
    char tmp[1024];
    tmp[0] = '\0';
    if (fallback_name && fallback_name[0]) {
        wide_to_utf8_buf(fallback_name, (uint8_t *)tmp, sizeof(tmp));
        ascii_lower_copy(out, tmp, cap);
        return;
    }
    HANDLE hproc = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
    if (hproc) {
        wchar_t path[1024];
        DWORD plen = 1024;
        if (QueryFullProcessImageNameW(hproc, 0, path, &plen)) {
            const wchar_t *slash = wcsrchr(path, L'\\');
            const wchar_t *base = slash ? (slash + 1) : path;
            wide_to_utf8_buf(base, (uint8_t *)tmp, sizeof(tmp));
            ascii_lower_copy(out, tmp, cap);
        }
        CloseHandle(hproc);
    }
}

int32_t idle_proc_is_running(const uint8_t *exe_name, size_t len) {
    char *target = utf8_to_cstr_lower_dup(exe_name, len);
    if (!target || !target[0]) {
        free(target);
        return 0;
    }

    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) {
        free(target);
        return 0;
    }

    int32_t found = 0;
    PROCESSENTRY32W pe;
    pe.dwSize = sizeof(pe);
    if (Process32FirstW(snap, &pe)) {
        do {
            char name_lower[512];
            get_exe_basename_lower(pe.th32ProcessID, pe.szExeFile, name_lower, sizeof(name_lower));
            if (strcmp(name_lower, target) == 0) {
                found = 1;
                break;
            }
        } while (Process32NextW(snap, &pe));
    }

    CloseHandle(snap);
    free(target);
    return found;
}

int32_t idle_proc_any_cmdline_matches(
    const uint8_t *exe_csv, size_t exe_csv_len,
    const uint8_t *needles_pipe, size_t needles_len
) {
    char *csv = utf8_to_cstr_lower_dup(exe_csv, exe_csv_len);
    char *needles = utf8_to_cstr_lower_dup(needles_pipe, needles_len);
    if (!csv || !needles || !needles[0]) {
        free(csv);
        free(needles);
        return 0;
    }

    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) {
        free(csv);
        free(needles);
        return 0;
    }

    int32_t found = 0;
    char cmd_raw[4096];
    char cmd_lower[4096];
    PROCESSENTRY32W pe;
    pe.dwSize = sizeof(pe);
    if (Process32FirstW(snap, &pe)) {
        do {
            char name_lower[512];
            get_exe_basename_lower(pe.th32ProcessID, pe.szExeFile, name_lower, sizeof(name_lower));
            if (!csv_contains_name(csv, name_lower)) continue;
            if (read_process_cmdline_utf8(pe.th32ProcessID, cmd_raw, sizeof(cmd_raw))) {
                ascii_lower_copy(cmd_lower, cmd_raw, sizeof(cmd_lower));
                if (pipe_any_substr(needles, cmd_lower)) {
                    found = 1;
                    break;
                }
            }
        } while (Process32NextW(snap, &pe));
    }

    CloseHandle(snap);
    free(csv);
    free(needles);
    return found;
}

// -------- Window Enumeration & Maximize --------

typedef struct {
    const char *exe_csv_lower;
    const char *keywords_lower;
    int32_t regular_mode;
    int32_t found;
    int32_t do_maximize;
} WinSearchCtx;

static int is_regular_browser_title(const char *title_lower, const char *exe_lower) {
    if (strcmp(exe_lower, "chrome.exe") == 0) {
        return ends_with_ci(title_lower, " - google chrome") || strcmp(title_lower, "google chrome") == 0;
    }
    if (strcmp(exe_lower, "msedge.exe") == 0) {
        return strstr(title_lower, "microsoft edge") != NULL;
    }
    if (strcmp(exe_lower, "brave.exe") == 0) {
        return ends_with_ci(title_lower, " - brave") || strcmp(title_lower, "brave") == 0;
    }
    if (strcmp(exe_lower, "firefox.exe") == 0) {
        // Regular Firefox titles end with " - Mozilla Firefox" or " \xe2\x80\x94 Mozilla Firefox" (em-dash)
        return ends_with_ci(title_lower, "mozilla firefox");
    }
    return 0;
}

static BOOL CALLBACK enum_win_match_cb(HWND hwnd, LPARAM lparam) {
    WinSearchCtx *ctx = (WinSearchCtx *)lparam;
    if (!IsWindowVisible(hwnd)) return TRUE;

    wchar_t wtitle[512];
    int tlen = GetWindowTextW(hwnd, wtitle, 512);
    if (tlen <= 0) return TRUE;

    DWORD pid = 0;
    GetWindowThreadProcessId(hwnd, &pid);
    if (!pid) return TRUE;

    char exe_lower[512];
    exe_lower[0] = '\0';
    get_exe_basename_lower(pid, NULL, exe_lower, sizeof(exe_lower));
    if (!csv_contains_name(ctx->exe_csv_lower, exe_lower)) return TRUE;

    char title_raw[1024];
    char title_lower[1024];
    wide_to_utf8_buf(wtitle, (uint8_t *)title_raw, sizeof(title_raw));
    ascii_lower_copy(title_lower, title_raw, sizeof(title_lower));

    int is_regular = is_regular_browser_title(title_lower, exe_lower);
    if (ctx->regular_mode == 1) {
        if (is_regular) {
            ctx->found = 1;
            if (ctx->do_maximize) ShowWindow(hwnd, SW_MAXIMIZE);
            return FALSE;
        }
    } else {
        // Standalone PWA window: exclude regular browser windows with tabs/URL bar
        if (!is_regular && pipe_any_substr(ctx->keywords_lower, title_lower)) {
            ctx->found = 1;
            if (ctx->do_maximize) ShowWindow(hwnd, SW_MAXIMIZE);
            return FALSE;
        }
    }
    return TRUE;
}

int32_t idle_window_has_matching_title(
    const uint8_t *exe_csv, size_t exe_csv_len,
    const uint8_t *keywords_pipe, size_t keywords_len,
    int32_t regular_mode
) {
    char *csv = utf8_to_cstr_lower_dup(exe_csv, exe_csv_len);
    char *kws = utf8_to_cstr_lower_dup(keywords_pipe, keywords_len);
    if (!csv || !kws) {
        free(csv);
        free(kws);
        return 0;
    }
    WinSearchCtx ctx;
    ctx.exe_csv_lower = csv;
    ctx.keywords_lower = kws;
    ctx.regular_mode = regular_mode;
    ctx.found = 0;
    ctx.do_maximize = 0;
    EnumWindows(enum_win_match_cb, (LPARAM)&ctx);
    free(csv);
    free(kws);
    return ctx.found;
}

typedef struct {
    DWORD root_pid;
    int32_t retries;
    int32_t delay_ms;
} MaxPidArgs;

static int pid_in_set(DWORD pid, const DWORD *set, size_t count) {
    for (size_t i = 0; i < count; i++) {
        if (set[i] == pid) return 1;
    }
    return 0;
}

typedef struct {
    const DWORD *pids;
    size_t count;
    int found;
} MaxPidEnumCtx;

static BOOL CALLBACK enum_max_pid_cb(HWND hwnd, LPARAM lparam) {
    MaxPidEnumCtx *ctx = (MaxPidEnumCtx *)lparam;
    if (!IsWindowVisible(hwnd)) return TRUE;
    DWORD pid = 0;
    GetWindowThreadProcessId(hwnd, &pid);
    if (pid_in_set(pid, ctx->pids, ctx->count)) {
        ShowWindow(hwnd, SW_MAXIMIZE);
        ctx->found = 1;
    }
    return TRUE;
}

static void collect_pid_tree(DWORD root_pid, DWORD *pids, size_t *count, size_t cap) {
    if (*count >= cap) return;
    pids[(*count)++] = root_pid;
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) return;
    int added = 1;
    while (added && *count < cap) {
        added = 0;
        PROCESSENTRY32W pe;
        pe.dwSize = sizeof(pe);
        if (Process32FirstW(snap, &pe)) {
            do {
                if (pid_in_set(pe.th32ParentProcessID, pids, *count) &&
                    !pid_in_set(pe.th32ProcessID, pids, *count)) {
                    if (*count < cap) {
                        pids[(*count)++] = pe.th32ProcessID;
                        added = 1;
                    }
                }
            } while (Process32NextW(snap, &pe));
        }
    }
    CloseHandle(snap);
}

static DWORD WINAPI maximize_pid_thread(LPVOID param) {
    MaxPidArgs *args = (MaxPidArgs *)param;
    for (int32_t i = 0; i < args->retries; i++) {
        Sleep((DWORD)args->delay_ms);
        DWORD pids[256];
        size_t count = 0;
        collect_pid_tree(args->root_pid, pids, &count, 256);
        MaxPidEnumCtx ctx = { pids, count, 0 };
        EnumWindows(enum_max_pid_cb, (LPARAM)&ctx);
        if (ctx.found) break;
    }
    free(args);
    return 0;
}

void idle_maximize_pid_windows(uint32_t pid, int32_t retries, int32_t delay_ms) {
    if (pid == 0 || retries <= 0) return;
    MaxPidArgs *args = (MaxPidArgs *)malloc(sizeof(MaxPidArgs));
    if (!args) return;
    args->root_pid = (DWORD)pid;
    args->retries = retries;
    args->delay_ms = delay_ms > 0 ? delay_ms : 250;
    HANDLE th = CreateThread(NULL, 0, maximize_pid_thread, args, 0, NULL);
    if (th) CloseHandle(th);
    else free(args);
}

typedef struct {
    char *exe_csv;
    char *keywords;
    int32_t retries;
    int32_t delay_ms;
} MaxTitleArgs;

static DWORD WINAPI maximize_title_thread(LPVOID param) {
    MaxTitleArgs *args = (MaxTitleArgs *)param;
    for (int32_t i = 0; i < args->retries; i++) {
        Sleep((DWORD)args->delay_ms);
        WinSearchCtx ctx;
        ctx.exe_csv_lower = args->exe_csv;
        ctx.keywords_lower = args->keywords;
        ctx.regular_mode = 0;
        ctx.found = 0;
        ctx.do_maximize = 1;
        EnumWindows(enum_win_match_cb, (LPARAM)&ctx);
        if (ctx.found) break;
    }
    free(args->exe_csv);
    free(args->keywords);
    free(args);
    return 0;
}

void idle_maximize_title_windows(
    const uint8_t *exe_csv, size_t exe_csv_len,
    const uint8_t *keywords_pipe, size_t keywords_len,
    int32_t retries, int32_t delay_ms
) {
    if (retries <= 0) return;
    MaxTitleArgs *args = (MaxTitleArgs *)malloc(sizeof(MaxTitleArgs));
    if (!args) return;
    args->exe_csv = utf8_to_cstr_lower_dup(exe_csv, exe_csv_len);
    args->keywords = utf8_to_cstr_lower_dup(keywords_pipe, keywords_len);
    args->retries = retries;
    args->delay_ms = delay_ms > 0 ? delay_ms : 250;
    if (!args->exe_csv || !args->keywords) {
        free(args->exe_csv);
        free(args->keywords);
        free(args);
        return;
    }
    HANDLE th = CreateThread(NULL, 0, maximize_title_thread, args, 0, NULL);
    if (th) CloseHandle(th);
    else {
        free(args->exe_csv);
        free(args->keywords);
        free(args);
    }
}

// -------- Process & URL Launching --------

static DWORD find_explorer_shell_pid(void) {
    HWND shell_hwnd = GetShellWindow();
    DWORD pid = 0;
    if (shell_hwnd) {
        GetWindowThreadProcessId(shell_hwnd, &pid);
    }
    return pid;
}

// Spawn via explorer.exe as the parent process so the child is outside Windows Terminal's
// ConPTY session and Job Object (closing/quitting IDLE never closes launched apps).
static int launch_with_explorer_parent(
    const wchar_t *wexe,
    const wchar_t *wcmd,
    const wchar_t *wcwd,
    DWORD extra_flags,
    int32_t maximize,
    uint32_t *out_pid
) {
    DWORD exp_pid = find_explorer_shell_pid();
    if (!exp_pid) return -1;

    HANDLE hParent = OpenProcess(PROCESS_CREATE_PROCESS, FALSE, exp_pid);
    if (!hParent) return -1;

    SIZE_T attr_size = 0;
    InitializeProcThreadAttributeList(NULL, 1, 0, &attr_size);
    if (attr_size == 0) {
        CloseHandle(hParent);
        return -1;
    }

    LPPROC_THREAD_ATTRIBUTE_LIST attr_list = (LPPROC_THREAD_ATTRIBUTE_LIST)malloc(attr_size);
    if (!attr_list || !InitializeProcThreadAttributeList(attr_list, 1, 0, &attr_size)) {
        free(attr_list);
        CloseHandle(hParent);
        return -1;
    }

    if (!UpdateProcThreadAttribute(
            attr_list,
            0,
            PROC_THREAD_ATTRIBUTE_PARENT_PROCESS,
            &hParent,
            sizeof(HANDLE),
            NULL,
            NULL
        )) {
        DeleteProcThreadAttributeList(attr_list);
        free(attr_list);
        CloseHandle(hParent);
        return -1;
    }

    size_t cmd_chars = wcslen(wcmd) + 1;
    wchar_t *wcmd_mut = (wchar_t *)malloc(cmd_chars * sizeof(wchar_t));
    if (!wcmd_mut) {
        DeleteProcThreadAttributeList(attr_list);
        free(attr_list);
        CloseHandle(hParent);
        return -1;
    }
    memcpy(wcmd_mut, wcmd, cmd_chars * sizeof(wchar_t));

    STARTUPINFOEXW siex;
    memset(&siex, 0, sizeof(siex));
    siex.StartupInfo.cb = sizeof(siex);
    if (maximize) {
        siex.StartupInfo.dwFlags = STARTF_USESHOWWINDOW;
        siex.StartupInfo.wShowWindow = SW_SHOWMAXIMIZED;
    }
    siex.lpAttributeList = attr_list;

    PROCESS_INFORMATION pi;
    memset(&pi, 0, sizeof(pi));
    BOOL ok = CreateProcessW(
        wexe,
        wcmd_mut,
        NULL,
        NULL,
        FALSE,
        EXTENDED_STARTUPINFO_PRESENT | extra_flags,
        NULL,
        wcwd,
        &siex.StartupInfo,
        &pi
    );

    free(wcmd_mut);
    DeleteProcThreadAttributeList(attr_list);
    free(attr_list);
    CloseHandle(hParent);

    if (!ok) return -1;
    if (out_pid) *out_pid = (uint32_t)pi.dwProcessId;
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}

static int launch_url_via_explorer_com(const wchar_t *wurl) {
    if (!ensure_com_thread()) return -1;
    int rc = -1;

    IShellWindows *psw = NULL;
    HRESULT hr = CoCreateInstance(&CLSID_ShellWindows, NULL, CLSCTX_LOCAL_SERVER, &IID_IShellWindows, (void **)&psw);
    if (SUCCEEDED(hr) && psw) {
        VARIANT vEmpty, vLoc;
        VariantInit(&vEmpty);
        VariantInit(&vLoc);
        vLoc.vt = VT_I4;
        vLoc.lVal = CSIDL_DESKTOP;
        LONG hwnd_val = 0;
        IDispatch *pdisp = NULL;
        hr = IShellWindows_FindWindowSW(psw, &vLoc, &vEmpty, SWC_DESKTOP, &hwnd_val, SWFO_NEEDDISPATCH, &pdisp);
        if (SUCCEEDED(hr) && pdisp) {
            IServiceProvider *psp = NULL;
            hr = IDispatch_QueryInterface(pdisp, &IID_IServiceProvider, (void **)&psp);
            if (SUCCEEDED(hr) && psp) {
                IShellBrowser *psb = NULL;
                hr = IServiceProvider_QueryService(psp, &SID_STopLevelBrowser, &IID_IShellBrowser, (void **)&psb);
                if (SUCCEEDED(hr) && psb) {
                    IShellView *psv = NULL;
                    hr = IShellBrowser_QueryActiveShellView(psb, &psv);
                    if (SUCCEEDED(hr) && psv) {
                        IDispatch *pbg = NULL;
                        hr = IShellView_GetItemObject(psv, SVGIO_BACKGROUND, &IID_IDispatch, (void **)&pbg);
                        if (SUCCEEDED(hr) && pbg) {
                            IShellFolderViewDual *pfvd = NULL;
                            hr = IDispatch_QueryInterface(pbg, &IID_IShellFolderViewDual, (void **)&pfvd);
                            if (SUCCEEDED(hr) && pfvd) {
                                IDispatch *papp_disp = NULL;
                                hr = IShellFolderViewDual_get_Application(pfvd, &papp_disp);
                                if (SUCCEEDED(hr) && papp_disp) {
                                    IShellDispatch2 *psd = NULL;
                                    hr = IDispatch_QueryInterface(papp_disp, &IID_IShellDispatch2, (void **)&psd);
                                    if (SUCCEEDED(hr) && psd) {
                                        BSTR bFile = SysAllocString(wurl);
                                        VARIANT vArgs, vDir, vOp, vShow;
                                        VariantInit(&vArgs);
                                        VariantInit(&vDir);
                                        VariantInit(&vOp);
                                        VariantInit(&vShow);
                                        vArgs.vt = VT_BSTR; vArgs.bstrVal = SysAllocString(L"");
                                        vDir.vt = VT_BSTR; vDir.bstrVal = SysAllocString(L"");
                                        vOp.vt = VT_BSTR; vOp.bstrVal = SysAllocString(L"open");
                                        vShow.vt = VT_I4; vShow.lVal = SW_SHOWNORMAL;
                                        hr = IShellDispatch2_ShellExecute(psd, bFile, vArgs, vDir, vOp, vShow);
                                        if (SUCCEEDED(hr)) rc = 0;
                                        SysFreeString(bFile);
                                        VariantClear(&vArgs);
                                        VariantClear(&vDir);
                                        VariantClear(&vOp);
                                        VariantClear(&vShow);
                                        IShellDispatch2_Release(psd);
                                    }
                                    IDispatch_Release(papp_disp);
                                }
                                IShellFolderViewDual_Release(pfvd);
                            }
                            IDispatch_Release(pbg);
                        }
                        IShellView_Release(psv);
                    }
                    IShellBrowser_Release(psb);
                }
                IServiceProvider_Release(psp);
            }
            IDispatch_Release(pdisp);
        }
        IShellWindows_Release(psw);
    }
    return rc;
}

int32_t idle_launch_process(
    const uint8_t *exe, size_t exe_len,
    const uint8_t *cmdline, size_t cmdline_len,
    const uint8_t *cwd, size_t cwd_len,
    int32_t maximize,
    uint32_t *out_pid
) {
    if (out_pid) *out_pid = 0;
    wchar_t *wexe = utf8_to_wide_dup(exe, exe_len);
    wchar_t *wcmd = utf8_to_wide_dup(cmdline, cmdline_len);
    wchar_t *wcwd = (cwd_len > 0) ? utf8_to_wide_dup(cwd, cwd_len) : NULL;
    if (!wexe || !wcmd) {
        free(wexe);
        free(wcmd);
        free(wcwd);
        return -1;
    }

    int32_t rc = launch_with_explorer_parent(
        wexe,
        wcmd,
        wcwd,
        CREATE_NEW_PROCESS_GROUP,
        maximize,
        out_pid
    );

    if (rc != 0) {
        STARTUPINFOW si;
        memset(&si, 0, sizeof(si));
        si.cb = sizeof(si);
        if (maximize) {
            si.dwFlags = STARTF_USESHOWWINDOW;
            si.wShowWindow = SW_SHOWMAXIMIZED;
        }

        DWORD flags_to_try[3] = {
            CREATE_BREAKAWAY_FROM_JOB | DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            0
        };

        for (int i = 0; i < 3; i++) {
            PROCESS_INFORMATION pi;
            memset(&pi, 0, sizeof(pi));
            size_t cmd_chars = wcslen(wcmd) + 1;
            wchar_t *wcmd_mut = (wchar_t *)malloc(cmd_chars * sizeof(wchar_t));
            if (!wcmd_mut) break;
            memcpy(wcmd_mut, wcmd, cmd_chars * sizeof(wchar_t));

            BOOL ok = CreateProcessW(
                wexe,
                wcmd_mut,
                NULL,
                NULL,
                FALSE,
                flags_to_try[i],
                NULL,
                wcwd,
                &si,
                &pi
            );
            free(wcmd_mut);
            if (ok) {
                if (out_pid) *out_pid = (uint32_t)pi.dwProcessId;
                CloseHandle(pi.hThread);
                CloseHandle(pi.hProcess);
                rc = 0;
                break;
            }
        }
    }

    free(wexe);
    free(wcmd);
    free(wcwd);
    return rc;
}

int32_t idle_launch_shell_cmd(
    const uint8_t *cmd, size_t cmd_len,
    const uint8_t *cwd, size_t cwd_len
) {
    wchar_t *wcmd_body = utf8_to_wide_dup(cmd, cmd_len);
    wchar_t *wcwd = (cwd_len > 0) ? utf8_to_wide_dup(cwd, cwd_len) : NULL;
    if (!wcmd_body) {
        free(wcwd);
        return -1;
    }
    size_t full_len = wcslen(wcmd_body) + 32;
    wchar_t *wfull = (wchar_t *)malloc(full_len * sizeof(wchar_t));
    if (!wfull) {
        free(wcmd_body);
        free(wcwd);
        return -1;
    }
    _snwprintf_s(wfull, full_len, _TRUNCATE, L"cmd.exe /c %s", wcmd_body);

    int32_t rc = launch_with_explorer_parent(
        NULL,
        wfull,
        wcwd,
        CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
        0,
        NULL
    );

    if (rc != 0) {
        DWORD flags_to_try[2] = {
            CREATE_BREAKAWAY_FROM_JOB | DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
            DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
        };
        for (int i = 0; i < 2; i++) {
            STARTUPINFOW si;
            memset(&si, 0, sizeof(si));
            si.cb = sizeof(si);
            PROCESS_INFORMATION pi;
            memset(&pi, 0, sizeof(pi));
            BOOL ok = CreateProcessW(
                NULL,
                wfull,
                NULL,
                NULL,
                FALSE,
                flags_to_try[i],
                NULL,
                wcwd,
                &si,
                &pi
            );
            if (ok) {
                CloseHandle(pi.hThread);
                CloseHandle(pi.hProcess);
                rc = 0;
                break;
            }
        }
    }

    free(wfull);
    free(wcmd_body);
    free(wcwd);
    return rc;
}

int32_t idle_open_url(const uint8_t *url, size_t url_len) {
    wchar_t *wurl = utf8_to_wide_dup(url, url_len);
    if (!wurl) return -1;
    if (launch_url_via_explorer_com(wurl) == 0) {
        free(wurl);
        return 0;
    }
    HINSTANCE res = ShellExecuteW(NULL, L"open", wurl, NULL, NULL, SW_SHOWNORMAL);
    free(wurl);
    return ((intptr_t)res > 32) ? 0 : -1;
}

// -------- Background Pipe Subprocess (Voice Keyword Engine) --------

typedef struct {
    HANDLE hproc;
    HANDLE hread;
} IdlePipeProc;

uint64_t idle_spawn_pipe(const uint8_t *cmdline, size_t cmdline_len) {
    wchar_t *wcmd = utf8_to_wide_dup(cmdline, cmdline_len);
    if (!wcmd) return 0;

    SECURITY_ATTRIBUTES sa;
    memset(&sa, 0, sizeof(sa));
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;

    HANDLE hread = NULL;
    HANDLE hwrite = NULL;
    if (!CreatePipe(&hread, &hwrite, &sa, 0)) {
        free(wcmd);
        return 0;
    }
    SetHandleInformation(hread, HANDLE_FLAG_INHERIT, 0);

    STARTUPINFOW si;
    memset(&si, 0, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdOutput = hwrite;
    si.hStdError = NULL;
    si.hStdInput = NULL;

    PROCESS_INFORMATION pi;
    memset(&pi, 0, sizeof(pi));
    BOOL ok = CreateProcessW(
        NULL,
        wcmd,
        NULL,
        NULL,
        TRUE,
        CREATE_NO_WINDOW,
        NULL,
        NULL,
        &si,
        &pi
    );
    free(wcmd);
    CloseHandle(hwrite);
    if (!ok) {
        CloseHandle(hread);
        return 0;
    }
    CloseHandle(pi.hThread);

    IdlePipeProc *p = (IdlePipeProc *)malloc(sizeof(IdlePipeProc));
    if (!p) {
        TerminateProcess(pi.hProcess, 0);
        CloseHandle(pi.hProcess);
        CloseHandle(hread);
        return 0;
    }
    p->hproc = pi.hProcess;
    p->hread = hread;
    return (uint64_t)(uintptr_t)p;
}

int32_t idle_pipe_read_line(uint64_t handle, uint8_t *out, size_t cap) {
    if (!handle || !out || cap == 0) return -1;
    IdlePipeProc *p = (IdlePipeProc *)(uintptr_t)handle;
    DWORD avail = 0;
    if (!PeekNamedPipe(p->hread, NULL, 0, NULL, &avail, NULL)) {
        return -1;
    }
    if (avail == 0) {
        return 0;
    }
    size_t pos = 0;
    while (pos < cap) {
        DWORD got = 0;
        uint8_t ch = 0;
        if (!ReadFile(p->hread, &ch, 1, &got, NULL) || got == 0) {
            break;
        }
        if (ch == '\n') break;
        if (ch != '\r') {
            out[pos++] = ch;
        }
        if (!PeekNamedPipe(p->hread, NULL, 0, NULL, &avail, NULL) || avail == 0) {
            break;
        }
    }
    return (int32_t)pos;
}

void idle_pipe_close(uint64_t handle) {
    if (!handle) return;
    IdlePipeProc *p = (IdlePipeProc *)(uintptr_t)handle;
    if (p->hproc) {
        TerminateProcess(p->hproc, 0);
        WaitForSingleObject(p->hproc, 500);
        CloseHandle(p->hproc);
    }
    if (p->hread) {
        CloseHandle(p->hread);
    }
    free(p);
}

// -------- SAPI5 TTS (async COM thread) --------

typedef struct {
    wchar_t *text;
    int32_t rate;
    int32_t volume_pct;
} TtsArgs;

static DWORD WINAPI tts_thread(LPVOID param) {
    TtsArgs *args = (TtsArgs *)param;
    int did_init = 0;
    if (ensure_com(&did_init)) {
        ISpVoice *voice = NULL;
        if (SUCCEEDED(CoCreateInstance(&CLSID_SpVoice, NULL, CLSCTX_ALL, &IID_ISpVoice, (void **)&voice)) && voice) {
            // Map Python speech_rate (~175 wpm) to SAPI Rate (-10..10)
            long sapi_rate = (args->rate - 175) / 20;
            if (sapi_rate < -10) sapi_rate = -10;
            if (sapi_rate > 10) sapi_rate = 10;
            ISpVoice_SetRate(voice, sapi_rate);
            USHORT vol = (USHORT)(args->volume_pct < 0 ? 0 : (args->volume_pct > 100 ? 100 : args->volume_pct));
            ISpVoice_SetVolume(voice, vol);
            ISpVoice_Speak(voice, args->text, 0, NULL);
            ISpVoice_Release(voice);
        }
        if (did_init) CoUninitialize();
    }
    free(args->text);
    free(args);
    return 0;
}

void idle_tts_speak_async(const uint8_t *text, size_t len, int32_t rate, int32_t volume_pct) {
    if (!text || len == 0) return;
    TtsArgs *args = (TtsArgs *)malloc(sizeof(TtsArgs));
    if (!args) return;
    args->text = utf8_to_wide_dup(text, len);
    args->rate = rate;
    args->volume_pct = volume_pct;
    if (!args->text) {
        free(args);
        return;
    }
    HANDLE th = CreateThread(NULL, 0, tts_thread, args, 0, NULL);
    if (th) CloseHandle(th);
    else {
        free(args->text);
        free(args);
    }
}
