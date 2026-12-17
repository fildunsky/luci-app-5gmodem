// Unicode GUI bootstrap. Resolve the embedded runtime beside the executable.
typedef unsigned short WCHAR;
typedef unsigned long DWORD;
typedef void *HANDLE;
#define API __declspec(dllimport) __stdcall
API DWORD GetModuleFileNameW(HANDLE, WCHAR *, DWORD);
API void ExitProcess(DWORD);
API int MessageBoxW(HANDLE, const WCHAR *, const WCHAR *, unsigned);
API HANDLE ShellExecuteW(HANDLE, const WCHAR *, const WCHAR *, const WCHAR *, const WCHAR *, int);

static WCHAR directory[32768], python[32768];
static const WCHAR runtime[] = L"app\\runtime\\pythonw.exe";

void entry(void) {
    DWORD length = GetModuleFileNameW(0, directory, 32768);
    if (length && length < 32768) {
        while (length && directory[length - 1] != '\\') --length;
        if (length && length + sizeof(runtime)/sizeof(WCHAR) <= 32768) {
            directory[length] = 0;
            for (DWORD i = 0; i < length; ++i) python[i] = directory[i];
            for (DWORD j = 0; j < sizeof(runtime)/sizeof(WCHAR); ++j) python[length+j] = runtime[j];
            if ((__INTPTR_TYPE__)ShellExecuteW(0, L"open", python, L"-X utf8 start.py", directory, 1) > 32)
                ExitProcess(0);
        }
    }
    MessageBoxW(0, L"Extract the complete 5gmodem Web ZIP before launching.", L"5gmodem Web", 0x10);
    ExitProcess(1);
}
