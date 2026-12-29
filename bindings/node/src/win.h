/* The few system functions addon.c needs on Windows, declared here so that building it takes Clang alone
   and no Windows SDK, like the rest of turboimg. */
#pragma once
#include <stddef.h>
#include <stdint.h>

#define IMPORT __declspec(dllimport)
#define MAX_PATH 260
#define CP_UTF8 65001
#define ENOENT 2
#define EINVAL 22
#define SEEK_SET 0
#define SEEK_END 2
#define GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT 2
#define GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS 4
typedef void *HMODULE;
typedef const char *LPCSTR;
typedef struct file FILE;

IMPORT int GetModuleHandleExA(unsigned long flags, LPCSTR name, HMODULE *out);
IMPORT unsigned long GetModuleFileNameA(HMODULE module, char *out, unsigned long size);
IMPORT HMODULE LoadLibraryA(LPCSTR path);
IMPORT void *GetProcAddress(HMODULE module, LPCSTR name);
IMPORT unsigned long GetLastError(void);
IMPORT int MultiByteToWideChar(unsigned page, unsigned long flags, LPCSTR text, int n, wchar_t *out, int room);
IMPORT int CreateDirectoryW(const wchar_t *path, void *security);

IMPORT int *_errno(void);
#define errno (*_errno())
IMPORT FILE *_wfopen(const wchar_t *path, const wchar_t *mode);
IMPORT int _fseeki64(FILE *, long long, int);
IMPORT long long _ftelli64(FILE *);
IMPORT size_t fread(void *, size_t, size_t, FILE *);
IMPORT size_t fwrite(const void *, size_t, size_t, FILE *);
IMPORT int fclose(FILE *);
IMPORT void *malloc(size_t);
IMPORT void *calloc(size_t, size_t);
IMPORT void free(void *);
IMPORT char *getenv(const char *);
IMPORT int atoi(const char *);
IMPORT char *strerror(int);
IMPORT char *strrchr(const char *, int);
size_t strlen(const char *);
void *memcpy(void *, const void *, size_t);
void *memset(void *, int, size_t);
int memcmp(const void *, const void *, size_t);
int snprintf(char *out, size_t size, const char *format, ...); /* in tools/windows/crt.c */
