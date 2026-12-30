#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN

#include <windows.h>
#include <objbase.h>
#include <oleauto.h>
#include <taskschd.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

static int task_ensure_com(int *did_init) {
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

static BSTR task_utf8_to_bstr(const uint8_t *s, size_t len) {
    if (!s || len == 0) {
        return SysAllocString(L"");
    }
    int wlen = MultiByteToWideChar(CP_UTF8, 0, (const char *)s, (int)len, NULL, 0);
    if (wlen <= 0) {
        return SysAllocString(L"");
    }
    wchar_t *wbuf = (wchar_t *)malloc((size_t)(wlen + 1) * sizeof(wchar_t));
    if (!wbuf) return NULL;
    MultiByteToWideChar(CP_UTF8, 0, (const char *)s, (int)len, wbuf, wlen);
    wbuf[wlen] = L'\0';
    BSTR b = SysAllocString(wbuf);
    free(wbuf);
    return b;
}

static BSTR task_current_user_bstr(void) {
    wchar_t domain[256];
    wchar_t user[256];
    wchar_t combined[520];

    domain[0] = L'\0';
    user[0] = L'\0';

    DWORD dlen = GetEnvironmentVariableW(L"USERDOMAIN", domain, 256);
    DWORD ulen = GetEnvironmentVariableW(L"USERNAME", user, 256);
    if (ulen == 0 || ulen >= 256) {
        DWORD sz = 256;
        if (!GetUserNameW(user, &sz)) {
            return NULL;
        }
    }

    if (dlen > 0 && dlen < 256 && domain[0] != L'\0') {
        size_t dl = wcslen(domain);
        size_t ul = wcslen(user);
        if (dl + 1 + ul + 1 <= 520) {
            memcpy(combined, domain, dl * sizeof(wchar_t));
            combined[dl] = L'\\';
            memcpy(combined + dl + 1, user, (ul + 1) * sizeof(wchar_t));
            return SysAllocString(combined);
        }
    }
    return SysAllocString(user);
}

static HRESULT task_connect_root(ITaskService **out_svc, ITaskFolder **out_root) {
    *out_svc = NULL;
    *out_root = NULL;

    ITaskService *svc = NULL;
    HRESULT hr = CoCreateInstance(
        &CLSID_TaskScheduler,
        NULL,
        CLSCTX_INPROC_SERVER,
        &IID_ITaskService,
        (void **)&svc
    );
    if (FAILED(hr) || !svc) return FAILED(hr) ? hr : E_FAIL;

    VARIANT v_empty;
    VariantInit(&v_empty);

    hr = ITaskService_Connect(svc, v_empty, v_empty, v_empty, v_empty);
    if (FAILED(hr)) {
        ITaskService_Release(svc);
        return hr;
    }

    BSTR root_path = SysAllocString(L"\\");
    if (!root_path) {
        ITaskService_Release(svc);
        return E_OUTOFMEMORY;
    }

    ITaskFolder *root = NULL;
    hr = ITaskService_GetFolder(svc, root_path, &root);
    SysFreeString(root_path);
    if (FAILED(hr) || !root) {
        ITaskService_Release(svc);
        return FAILED(hr) ? hr : E_FAIL;
    }

    *out_svc = svc;
    *out_root = root;
    return S_OK;
}

int32_t idle_task_is_enabled(const uint8_t *name, size_t len) {
    if (!name || len == 0) return 0;

    int did_init = 0;
    if (!task_ensure_com(&did_init)) return 0;

    BSTR bname = task_utf8_to_bstr(name, len);
    if (!bname) {
        if (did_init) CoUninitialize();
        return 0;
    }

    ITaskService *svc = NULL;
    ITaskFolder *root = NULL;
    IRegisteredTask *task = NULL;
    int32_t exists = 0;

    if (SUCCEEDED(task_connect_root(&svc, &root))) {
        HRESULT hr = ITaskFolder_GetTask(root, bname, &task);
        if (SUCCEEDED(hr) && task) {
            exists = 1;
            IRegisteredTask_Release(task);
        }
    }

    if (root) ITaskFolder_Release(root);
    if (svc) ITaskService_Release(svc);
    SysFreeString(bname);
    if (did_init) CoUninitialize();
    return exists;
}

int32_t idle_task_register_logon(
    const uint8_t *name, size_t name_len,
    const uint8_t *exe, size_t exe_len,
    const uint8_t *args, size_t args_len,
    const uint8_t *cwd, size_t cwd_len,
    const uint8_t *desc, size_t desc_len
) {
    if (!name || name_len == 0 || !exe || exe_len == 0) return -1;

    int did_init = 0;
    if (!task_ensure_com(&did_init)) return -1;

    int32_t rc = -1;
    BSTR bname = task_utf8_to_bstr(name, name_len);
    BSTR bexe = task_utf8_to_bstr(exe, exe_len);
    BSTR bargs = (args && args_len > 0) ? task_utf8_to_bstr(args, args_len) : NULL;
    BSTR bcwd = (cwd && cwd_len > 0) ? task_utf8_to_bstr(cwd, cwd_len) : NULL;
    BSTR bdesc = (desc && desc_len > 0) ? task_utf8_to_bstr(desc, desc_len) : NULL;
    BSTR buser = task_current_user_bstr();
    BSTR blimit = SysAllocString(L"PT0S");

    ITaskService *svc = NULL;
    ITaskFolder *root = NULL;
    ITaskDefinition *def = NULL;
    IRegistrationInfo *reg_info = NULL;
    IPrincipal *principal = NULL;
    ITaskSettings *settings = NULL;
    ITriggerCollection *triggers = NULL;
    ITrigger *trigger = NULL;
    ILogonTrigger *logon_trigger = NULL;
    IActionCollection *actions = NULL;
    IAction *action = NULL;
    IExecAction *exec_action = NULL;
    IRegisteredTask *registered = NULL;

    if (!bname || !bexe || !buser || !blimit) goto cleanup;
    if (args && args_len > 0 && !bargs) goto cleanup;
    if (cwd && cwd_len > 0 && !bcwd) goto cleanup;
    if (desc && desc_len > 0 && !bdesc) goto cleanup;

    if (FAILED(task_connect_root(&svc, &root))) goto cleanup;

    HRESULT hr = ITaskService_NewTask(svc, 0, &def);
    if (FAILED(hr) || !def) goto cleanup;

    if (bdesc) {
        hr = ITaskDefinition_get_RegistrationInfo(def, &reg_info);
        if (FAILED(hr) || !reg_info) goto cleanup;
        hr = IRegistrationInfo_put_Description(reg_info, bdesc);
        if (FAILED(hr)) goto cleanup;
    }

    hr = ITaskDefinition_get_Principal(def, &principal);
    if (FAILED(hr) || !principal) goto cleanup;
    hr = IPrincipal_put_UserId(principal, buser);
    if (FAILED(hr)) goto cleanup;
    hr = IPrincipal_put_LogonType(principal, TASK_LOGON_INTERACTIVE_TOKEN);
    if (FAILED(hr)) goto cleanup;
    hr = IPrincipal_put_RunLevel(principal, TASK_RUNLEVEL_LUA);
    if (FAILED(hr)) goto cleanup;

    hr = ITaskDefinition_get_Settings(def, &settings);
    if (FAILED(hr) || !settings) goto cleanup;
    hr = ITaskSettings_put_DisallowStartIfOnBatteries(settings, VARIANT_FALSE);
    if (FAILED(hr)) goto cleanup;
    hr = ITaskSettings_put_StopIfGoingOnBatteries(settings, VARIANT_FALSE);
    if (FAILED(hr)) goto cleanup;
    hr = ITaskSettings_put_ExecutionTimeLimit(settings, blimit);
    if (FAILED(hr)) goto cleanup;
    hr = ITaskSettings_put_MultipleInstances(settings, TASK_INSTANCES_IGNORE_NEW);
    if (FAILED(hr)) goto cleanup;

    hr = ITaskDefinition_get_Triggers(def, &triggers);
    if (FAILED(hr) || !triggers) goto cleanup;
    hr = ITriggerCollection_Create(triggers, TASK_TRIGGER_LOGON, &trigger);
    if (FAILED(hr) || !trigger) goto cleanup;
    hr = ITrigger_QueryInterface(trigger, &IID_ILogonTrigger, (void **)&logon_trigger);
    if (FAILED(hr) || !logon_trigger) goto cleanup;
    hr = ILogonTrigger_put_UserId(logon_trigger, buser);
    if (FAILED(hr)) goto cleanup;

    hr = ITaskDefinition_get_Actions(def, &actions);
    if (FAILED(hr) || !actions) goto cleanup;
    hr = IActionCollection_Create(actions, TASK_ACTION_EXEC, &action);
    if (FAILED(hr) || !action) goto cleanup;
    hr = IAction_QueryInterface(action, &IID_IExecAction, (void **)&exec_action);
    if (FAILED(hr) || !exec_action) goto cleanup;
    hr = IExecAction_put_Path(exec_action, bexe);
    if (FAILED(hr)) goto cleanup;
    if (bargs) {
        hr = IExecAction_put_Arguments(exec_action, bargs);
        if (FAILED(hr)) goto cleanup;
    }
    if (bcwd) {
        hr = IExecAction_put_WorkingDirectory(exec_action, bcwd);
        if (FAILED(hr)) goto cleanup;
    }

    VARIANT v_empty;
    VariantInit(&v_empty);
    VARIANT v_user;
    VariantInit(&v_user);
    v_user.vt = VT_BSTR;
    v_user.bstrVal = buser;

    hr = ITaskFolder_RegisterTaskDefinition(
        root,
        bname,
        def,
        TASK_CREATE_OR_UPDATE,
        v_user,
        v_empty,
        TASK_LOGON_INTERACTIVE_TOKEN,
        v_empty,
        &registered
    );
    if (SUCCEEDED(hr)) {
        rc = 0;
    }

cleanup:
    if (registered) IRegisteredTask_Release(registered);
    if (exec_action) IExecAction_Release(exec_action);
    if (action) IAction_Release(action);
    if (actions) IActionCollection_Release(actions);
    if (logon_trigger) ILogonTrigger_Release(logon_trigger);
    if (trigger) ITrigger_Release(trigger);
    if (triggers) ITriggerCollection_Release(triggers);
    if (settings) ITaskSettings_Release(settings);
    if (principal) IPrincipal_Release(principal);
    if (reg_info) IRegistrationInfo_Release(reg_info);
    if (def) ITaskDefinition_Release(def);
    if (root) ITaskFolder_Release(root);
    if (svc) ITaskService_Release(svc);

    if (blimit) SysFreeString(blimit);
    if (buser) SysFreeString(buser);
    if (bdesc) SysFreeString(bdesc);
    if (bcwd) SysFreeString(bcwd);
    if (bargs) SysFreeString(bargs);
    if (bexe) SysFreeString(bexe);
    if (bname) SysFreeString(bname);
    if (did_init) CoUninitialize();
    return rc;
}

int32_t idle_task_delete(const uint8_t *name, size_t len) {
    if (!name || len == 0) return -1;

    int did_init = 0;
    if (!task_ensure_com(&did_init)) return -1;

    BSTR bname = task_utf8_to_bstr(name, len);
    if (!bname) {
        if (did_init) CoUninitialize();
        return -1;
    }

    ITaskService *svc = NULL;
    ITaskFolder *root = NULL;
    int32_t rc = -1;

    if (SUCCEEDED(task_connect_root(&svc, &root))) {
        HRESULT hr = ITaskFolder_DeleteTask(root, bname, 0);
        if (SUCCEEDED(hr) ||
            hr == HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND) ||
            hr == HRESULT_FROM_WIN32(ERROR_PATH_NOT_FOUND)) {
            rc = 0;
        }
    }

    if (root) ITaskFolder_Release(root);
    if (svc) ITaskService_Release(svc);
    SysFreeString(bname);
    if (did_init) CoUninitialize();
    return rc;
}
