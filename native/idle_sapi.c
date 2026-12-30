#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN

#include <windows.h>
#include <objbase.h>
/* Prevent duplicate C-linkage const definitions when linked with idle_win32.c */
#define __SpeechStringConstants_MODULE_DEFINED__
#define __SpeechConstants_MODULE_DEFINED__
#include <sapi.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <ctype.h>

#define IDLE_SAPI_QUEUE_CAP 32
#define IDLE_SAPI_ITEM_CAP  512

typedef struct {
    CRITICAL_SECTION cs;
    char items[IDLE_SAPI_QUEUE_CAP][IDLE_SAPI_ITEM_CAP];
    size_t item_lens[IDLE_SAPI_QUEUE_CAP];
    size_t head;
    size_t tail;
    size_t count;

    HANDLE stop_event;
    HANDLE ctrl_event;
    HANDLE thread;

    char *keywords_pipe;
    size_t keywords_len;

    volatile LONG desired_paused;
    volatile LONG stopped;
    volatile LONG fatal_error;
} IdleSapiCtx;

static wchar_t *sapi_utf8_to_wide_dup(const char *s, size_t len) {
    if (!s || len == 0) {
        return (wchar_t *)calloc(1, sizeof(wchar_t));
    }
    int wlen = MultiByteToWideChar(CP_UTF8, 0, s, (int)len, NULL, 0);
    if (wlen <= 0) {
        return (wchar_t *)calloc(1, sizeof(wchar_t));
    }
    wchar_t *wbuf = (wchar_t *)malloc((size_t)(wlen + 1) * sizeof(wchar_t));
    if (!wbuf) return NULL;
    MultiByteToWideChar(CP_UTF8, 0, s, (int)len, wbuf, wlen);
    wbuf[wlen] = L'\0';
    return wbuf;
}

static size_t sapi_wide_to_utf8_lower(const wchar_t *ws, char *out, size_t out_cap) {
    if (!ws || !out || out_cap == 0) return 0;
    int needed = WideCharToMultiByte(CP_UTF8, 0, ws, -1, out, (int)out_cap, NULL, NULL);
    if (needed <= 1) {
        out[0] = '\0';
        return 0;
    }
    size_t n = (size_t)(needed - 1);
    for (size_t i = 0; i < n; i++) {
        out[i] = (char)tolower((unsigned char)out[i]);
    }
    out[n] = '\0';
    return n;
}

static void sapi_queue_push(IdleSapiCtx *ctx, const char *msg, size_t msg_len) {
    if (!ctx || !msg || msg_len == 0) return;
    if (msg_len >= IDLE_SAPI_ITEM_CAP) {
        msg_len = IDLE_SAPI_ITEM_CAP - 1;
    }
    EnterCriticalSection(&ctx->cs);
    if (ctx->count == IDLE_SAPI_QUEUE_CAP) {
        ctx->head = (ctx->head + 1) % IDLE_SAPI_QUEUE_CAP;
        ctx->count--;
    }
    memcpy(ctx->items[ctx->tail], msg, msg_len);
    ctx->items[ctx->tail][msg_len] = '\0';
    ctx->item_lens[ctx->tail] = msg_len;
    ctx->tail = (ctx->tail + 1) % IDLE_SAPI_QUEUE_CAP;
    ctx->count++;
    LeaveCriticalSection(&ctx->cs);
}

static int sapi_bind_default_audio_in(ISpRecognizer *recog) {
    ISpObjectTokenCategory *cat = NULL;
    ISpObjectToken *token = NULL;
    LPWSTR token_id = NULL;
    int ok = 0;

    HRESULT hr = CoCreateInstance(
        &CLSID_SpObjectTokenCategory,
        NULL,
        CLSCTX_INPROC_SERVER,
        &IID_ISpObjectTokenCategory,
        (void **)&cat
    );
    if (FAILED(hr) || !cat) goto cleanup;

    hr = ISpObjectTokenCategory_SetId(cat, SPCAT_AUDIOIN, FALSE);
    if (FAILED(hr)) goto cleanup;

    hr = ISpObjectTokenCategory_GetDefaultTokenId(cat, &token_id);
    if (FAILED(hr) || !token_id || !token_id[0]) goto cleanup;

    hr = CoCreateInstance(
        &CLSID_SpObjectToken,
        NULL,
        CLSCTX_INPROC_SERVER,
        &IID_ISpObjectToken,
        (void **)&token
    );
    if (FAILED(hr) || !token) goto cleanup;

    hr = ISpObjectToken_SetId(token, NULL, token_id, FALSE);
    if (FAILED(hr)) goto cleanup;

    hr = ISpRecognizer_SetInput(recog, (IUnknown *)token, TRUE);
    if (SUCCEEDED(hr)) {
        ok = 1;
    }

cleanup:
    if (token_id) CoTaskMemFree(token_id);
    if (token) ISpObjectToken_Release(token);
    if (cat) ISpObjectTokenCategory_Release(cat);
    return ok;
}

static int sapi_load_keywords_grammar(ISpRecoGrammar *grammar, const char *keywords_pipe, size_t len) {
    SPSTATEHANDLE rule_state = NULL;
    HRESULT hr = ISpRecoGrammar_GetRule(
        grammar,
        L"keywords",
        1,
        SPRAF_TopLevel | SPRAF_Active,
        TRUE,
        &rule_state
    );
    if (FAILED(hr) || !rule_state) {
        /* Try resetting to en-US if engine has no active default rule language */
        hr = ISpRecoGrammar_ResetGrammar(grammar, MAKELANGID(LANG_ENGLISH, SUBLANG_ENGLISH_US));
        if (FAILED(hr)) return 0;
        hr = ISpRecoGrammar_GetRule(
            grammar,
            L"keywords",
            1,
            SPRAF_TopLevel | SPRAF_Active,
            TRUE,
            &rule_state
        );
        if (FAILED(hr) || !rule_state) return 0;
    }

    ISpRecoGrammar_ClearRule(grammar, rule_state);

    size_t added = 0;
    const char *p = keywords_pipe;
    const char *end = keywords_pipe + len;
    while (p < end) {
        const char *sep = p;
        while (sep < end && *sep != '|') sep++;

        const char *tok_start = p;
        const char *tok_end = sep;
        while (tok_start < tok_end && (*tok_start == ' ' || *tok_start == '\t' || *tok_start == '\r' || *tok_start == '\n')) {
            tok_start++;
        }
        while (tok_end > tok_start && (tok_end[-1] == ' ' || tok_end[-1] == '\t' || tok_end[-1] == '\r' || tok_end[-1] == '\n')) {
            tok_end--;
        }

        if (tok_end > tok_start) {
            wchar_t *wkw = sapi_utf8_to_wide_dup(tok_start, (size_t)(tok_end - tok_start));
            if (wkw) {
                if (wkw[0] != L'\0') {
                    HRESULT whr = ISpRecoGrammar_AddWordTransition(
                        grammar,
                        rule_state,
                        NULL,
                        wkw,
                        L" ",
                        SPWT_LEXICAL,
                        1.0f,
                        NULL
                    );
                    if (SUCCEEDED(whr)) {
                        added++;
                    }
                }
                free(wkw);
            }
        }

        p = (sep < end) ? (sep + 1) : end;
    }

    if (added == 0) return 0;

    hr = ISpRecoGrammar_Commit(grammar, 0);
    if (FAILED(hr)) return 0;

    hr = ISpRecoGrammar_SetGrammarState(grammar, SPGS_ENABLED);
    if (FAILED(hr)) return 0;

    hr = ISpRecoGrammar_SetRuleState(grammar, NULL, NULL, SPRS_ACTIVE);
    if (FAILED(hr)) return 0;

    return 1;
}

static void sapi_apply_pause_state(
    ISpRecognizer *recog,
    ISpRecoGrammar *grammar,
    LONG paused,
    LONG *cur_paused
) {
    if (paused == *cur_paused) return;
    if (paused) {
        ISpRecoGrammar_SetRuleState(grammar, NULL, NULL, SPRS_INACTIVE);
        ISpRecognizer_SetRecoState(recog, SPRST_INACTIVE_WITH_PURGE);
    } else {
        ISpRecoGrammar_SetRuleState(grammar, NULL, NULL, SPRS_ACTIVE);
        ISpRecognizer_SetRecoState(recog, SPRST_ACTIVE);
    }
    *cur_paused = paused;
}

static void sapi_drain_events(IdleSapiCtx *ctx, ISpRecoContext *reco_ctx, LONG is_paused) {
    SPEVENT ev;
    ULONG fetched = 0;
    for (;;) {
        memset(&ev, 0, sizeof(ev));
        fetched = 0;
        HRESULT hr = ISpRecoContext_GetEvents(reco_ctx, 1, &ev, &fetched);
        if (hr != S_OK || fetched == 0) break;

        if (ev.eEventId == SPEI_RECOGNITION &&
            ev.elParamType == SPET_LPARAM_IS_OBJECT &&
            ev.lParam != 0 &&
            !is_paused) {
            ISpRecoResult *result = (ISpRecoResult *)ev.lParam;
            LPWSTR wtext = NULL;
            SPPHRASE *phrase = NULL;
            float conf = 0.70f;

            if (SUCCEEDED(ISpRecoResult_GetPhrase(result, &phrase)) && phrase) {
                float rc = phrase->Rule.SREngineConfidence;
                if (rc >= 0.0f && rc <= 1.0f) {
                    conf = rc;
                } else if (phrase->Rule.ulCountOfElements > 0 && phrase->pElements) {
                    double sum = 0.0;
                    ULONG valid = 0;
                    for (ULONG ei = 0; ei < phrase->Rule.ulCountOfElements; ei++) {
                        float ec = phrase->pElements[ei].SREngineConfidence;
                        if (ec >= 0.0f && ec <= 1.0f) {
                            sum += (double)ec;
                            valid++;
                        }
                    }
                    if (valid > 0) {
                        conf = (float)(sum / (double)valid);
                    } else if (phrase->Rule.Confidence == SP_HIGH_CONFIDENCE) {
                        conf = 0.90f;
                    } else if (phrase->Rule.Confidence == SP_LOW_CONFIDENCE) {
                        conf = 0.40f;
                    } else {
                        conf = 0.70f;
                    }
                } else if (phrase->Rule.Confidence == SP_HIGH_CONFIDENCE) {
                    conf = 0.90f;
                } else if (phrase->Rule.Confidence == SP_LOW_CONFIDENCE) {
                    conf = 0.40f;
                } else {
                    conf = 0.70f;
                }
                CoTaskMemFree(phrase);
            }

            if (SUCCEEDED(ISpRecoResult_GetText(result, SP_GETWHOLEPHRASE, SP_GETWHOLEPHRASE, TRUE, &wtext, NULL)) && wtext) {
                char lower_buf[448];
                size_t l_len = sapi_wide_to_utf8_lower(wtext, lower_buf, sizeof(lower_buf));
                if (l_len > 0) {
                    char out_buf[IDLE_SAPI_ITEM_CAP];
                    int n = snprintf(out_buf, sizeof(out_buf), "KEYWORD|%s|%.2f", lower_buf, (double)conf);
                    if (n > 0) {
                        size_t push_len = (size_t)n;
                        if (push_len >= sizeof(out_buf)) push_len = sizeof(out_buf) - 1;
                        sapi_queue_push(ctx, out_buf, push_len);
                    }
                }
                CoTaskMemFree(wtext);
            }
        }

        /* Free any COM object or CoTaskMem payload attached to the SPEVENT */
        if (ev.lParam != 0) {
            if (ev.elParamType == SPET_LPARAM_IS_OBJECT) {
                IUnknown *punk = (IUnknown *)ev.lParam;
                IUnknown_Release(punk);
            } else if (ev.elParamType == SPET_LPARAM_IS_POINTER || ev.elParamType == SPET_LPARAM_IS_STRING) {
                CoTaskMemFree((void *)ev.lParam);
            }
        }
    }
}

static DWORD WINAPI sapi_worker_thread(LPVOID param) {
    IdleSapiCtx *ctx = (IdleSapiCtx *)param;
    int did_com_init = 0;

    HRESULT hr = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    if (SUCCEEDED(hr)) {
        did_com_init = 1;
    } else if (hr != RPC_E_CHANGED_MODE) {
        InterlockedExchange(&ctx->fatal_error, 1);
        InterlockedExchange(&ctx->stopped, 1);
        return 0;
    }

    while (WaitForSingleObject(ctx->stop_event, 0) != WAIT_OBJECT_0) {
        ISpRecognizer *recog = NULL;
        ISpRecoContext *reco_ctx = NULL;
        ISpRecoGrammar *grammar = NULL;
        int need_retry_wait = 0;

        hr = CoCreateInstance(
            &CLSID_SpInprocRecognizer,
            NULL,
            CLSCTX_INPROC_SERVER,
            &IID_ISpRecognizer,
            (void **)&recog
        );
        if (FAILED(hr) || !recog) {
            InterlockedExchange(&ctx->fatal_error, 1);
            break;
        }

        if (!sapi_bind_default_audio_in(recog)) {
            /* Missing microphone: stay alive cleanly without crashing or busy-spinning */
            need_retry_wait = 1;
            goto cleanup_session;
        }

        hr = ISpRecognizer_CreateRecoContext(recog, &reco_ctx);
        if (FAILED(hr) || !reco_ctx) {
            InterlockedExchange(&ctx->fatal_error, 1);
            goto cleanup_session;
        }

        hr = ISpRecoContext_SetNotifyWin32Event(reco_ctx);
        if (FAILED(hr)) {
            InterlockedExchange(&ctx->fatal_error, 1);
            goto cleanup_session;
        }

        HANDLE sapi_event = ISpRecoContext_GetNotifyEventHandle(reco_ctx);
        if (!sapi_event || sapi_event == INVALID_HANDLE_VALUE) {
            InterlockedExchange(&ctx->fatal_error, 1);
            goto cleanup_session;
        }

        ULONGLONG interest = SPFEI(SPEI_RECOGNITION);
        hr = ISpRecoContext_SetInterest(reco_ctx, interest, interest);
        if (FAILED(hr)) {
            InterlockedExchange(&ctx->fatal_error, 1);
            goto cleanup_session;
        }

        hr = ISpRecoContext_CreateGrammar(reco_ctx, 1, &grammar);
        if (FAILED(hr) || !grammar) {
            InterlockedExchange(&ctx->fatal_error, 1);
            goto cleanup_session;
        }

        if (!sapi_load_keywords_grammar(grammar, ctx->keywords_pipe, ctx->keywords_len)) {
            InterlockedExchange(&ctx->fatal_error, 1);
            goto cleanup_session;
        }

        LONG cur_paused = InterlockedCompareExchange(&ctx->desired_paused, 0, 0);
        if (cur_paused) {
            ISpRecoGrammar_SetRuleState(grammar, NULL, NULL, SPRS_INACTIVE);
            hr = ISpRecognizer_SetRecoState(recog, SPRST_INACTIVE_WITH_PURGE);
        } else {
            hr = ISpRecognizer_SetRecoState(recog, SPRST_ACTIVE);
        }
        if (FAILED(hr)) {
            /* Audio device could not be activated right now; wait and retry cleanly */
            need_retry_wait = 1;
            goto cleanup_session;
        }

        HANDLE wait_handles[3] = { ctx->stop_event, ctx->ctrl_event, sapi_event };
        for (;;) {
            DWORD wr = WaitForMultipleObjects(3, wait_handles, FALSE, INFINITE);
            if (wr == WAIT_OBJECT_0) {
                break;
            } else if (wr == WAIT_OBJECT_0 + 1) {
                LONG want_paused = InterlockedCompareExchange(&ctx->desired_paused, 0, 0);
                sapi_apply_pause_state(recog, grammar, want_paused, &cur_paused);
                if (!cur_paused) {
                    sapi_drain_events(ctx, reco_ctx, cur_paused);
                }
            } else if (wr == WAIT_OBJECT_0 + 2) {
                sapi_drain_events(ctx, reco_ctx, cur_paused);
            } else {
                InterlockedExchange(&ctx->fatal_error, 1);
                break;
            }
        }

cleanup_session:
        if (grammar) ISpRecoGrammar_Release(grammar);
        if (reco_ctx) ISpRecoContext_Release(reco_ctx);
        if (recog) ISpRecognizer_Release(recog);

        if (InterlockedCompareExchange(&ctx->fatal_error, 0, 0) != 0) {
            break;
        }
        if (need_retry_wait) {
            if (WaitForSingleObject(ctx->stop_event, 2000) == WAIT_OBJECT_0) {
                break;
            }
        } else {
            break;
        }
    }

    if (did_com_init) {
        CoUninitialize();
    }
    InterlockedExchange(&ctx->stopped, 1);
    return 0;
}

uint64_t idle_sapi_start(const uint8_t *keywords_pipe, size_t len) {
    if (!keywords_pipe || len == 0) return 0;

    IdleSapiCtx *ctx = (IdleSapiCtx *)calloc(1, sizeof(IdleSapiCtx));
    if (!ctx) return 0;

    ctx->keywords_pipe = (char *)malloc(len + 1);
    if (!ctx->keywords_pipe) {
        free(ctx);
        return 0;
    }
    memcpy(ctx->keywords_pipe, keywords_pipe, len);
    ctx->keywords_pipe[len] = '\0';
    ctx->keywords_len = len;

    InitializeCriticalSection(&ctx->cs);
    ctx->stop_event = CreateEventW(NULL, TRUE, FALSE, NULL);
    ctx->ctrl_event = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (!ctx->stop_event || !ctx->ctrl_event) {
        if (ctx->stop_event) CloseHandle(ctx->stop_event);
        if (ctx->ctrl_event) CloseHandle(ctx->ctrl_event);
        DeleteCriticalSection(&ctx->cs);
        free(ctx->keywords_pipe);
        free(ctx);
        return 0;
    }

    ctx->thread = CreateThread(NULL, 0, sapi_worker_thread, ctx, 0, NULL);
    if (!ctx->thread) {
        CloseHandle(ctx->stop_event);
        CloseHandle(ctx->ctrl_event);
        DeleteCriticalSection(&ctx->cs);
        free(ctx->keywords_pipe);
        free(ctx);
        return 0;
    }

    return (uint64_t)(uintptr_t)ctx;
}

int32_t idle_sapi_poll(uint64_t handle, uint8_t *out, size_t cap) {
    if (handle == 0 || !out || cap == 0) return -1;
    IdleSapiCtx *ctx = (IdleSapiCtx *)(uintptr_t)handle;

    size_t n = 0;
    EnterCriticalSection(&ctx->cs);
    if (ctx->count > 0) {
        n = ctx->item_lens[ctx->head];
        if (n > cap) n = cap;
        memcpy(out, ctx->items[ctx->head], n);
        ctx->head = (ctx->head + 1) % IDLE_SAPI_QUEUE_CAP;
        ctx->count--;
    }
    LeaveCriticalSection(&ctx->cs);

    if (n > 0) {
        return (int32_t)n;
    }
    if (InterlockedCompareExchange(&ctx->stopped, 0, 0) != 0) {
        return -1;
    }
    return 0;
}

int32_t idle_sapi_set_paused(uint64_t handle, int32_t paused) {
    if (handle == 0) return -1;
    IdleSapiCtx *ctx = (IdleSapiCtx *)(uintptr_t)handle;
    if (InterlockedCompareExchange(&ctx->stopped, 0, 0) != 0) {
        return -1;
    }
    InterlockedExchange(&ctx->desired_paused, paused ? 1 : 0);
    SetEvent(ctx->ctrl_event);
    return 0;
}

void idle_sapi_stop(uint64_t handle) {
    if (handle == 0) return;
    IdleSapiCtx *ctx = (IdleSapiCtx *)(uintptr_t)handle;

    SetEvent(ctx->stop_event);
    if (ctx->thread) {
        DWORD wr = WaitForSingleObject(ctx->thread, 1500);
        if (wr != WAIT_OBJECT_0) {
            /* Do not free ctx while a hung thread may still touch it;
               in normal operation SAPI stops well within 1500ms. */
            CloseHandle(ctx->thread);
            return;
        }
        CloseHandle(ctx->thread);
    }

    CloseHandle(ctx->stop_event);
    CloseHandle(ctx->ctrl_event);
    DeleteCriticalSection(&ctx->cs);
    free(ctx->keywords_pipe);
    free(ctx);
}
