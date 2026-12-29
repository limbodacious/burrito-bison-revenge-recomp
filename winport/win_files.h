// Local data beside the executable. Check the opened handle before truncating
// anything, including the target of a hard link. Never follow a final symlink.
#pragma once
#include <windows.h>
#include <io.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>

static int bbr_directory(const wchar_t* path)
{
	DWORD a = GetFileAttributesW(path);
	return a != INVALID_FILE_ATTRIBUTES && (a & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) == FILE_ATTRIBUTE_DIRECTORY;
}

static FILE* bbr_open(const wchar_t* path, const char* mode)
{
	const int read = mode[0] == 'r', append = mode[0] == 'a';
	const DWORD create = read ? OPEN_EXISTING : strchr(mode, 'x') ? CREATE_NEW : OPEN_ALWAYS;
	HANDLE h = CreateFileW(path, read ? GENERIC_READ : GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_DELETE,
	                      NULL, create, FILE_FLAG_OPEN_REPARSE_POINT, NULL);
	if (h == INVALID_HANDLE_VALUE) return NULL;
	BY_HANDLE_FILE_INFORMATION info;
	if (GetFileType(h) != FILE_TYPE_DISK || !GetFileInformationByHandle(h, &info)
	    || (info.dwFileAttributes & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DIRECTORY))
	    || (!read && info.nNumberOfLinks != 1)
	    || (!read && !append && create != CREATE_NEW && !SetEndOfFile(h)))
	{
		CloseHandle(h);
		return NULL;
	}
	const int flags = (read ? _O_RDONLY : _O_WRONLY) | (append ? _O_APPEND : 0)
	                  | (strchr(mode, 'b') ? _O_BINARY : _O_TEXT) | _O_NOINHERIT;
	int fd = _open_osfhandle((intptr_t) h, flags);
	if (fd < 0) { CloseHandle(h); return NULL; }
	FILE* file = _fdopen(fd, create == CREATE_NEW ? "wb" : mode);
	if (!file) _close(fd);
	return file;
}

static FILE* bbr_open_a(const char* path, const char* mode)
{
	wchar_t wide[1024];
	return MultiByteToWideChar(CP_ACP, 0, path, -1, wide, 1024) ? bbr_open(wide, mode) : NULL;
}
