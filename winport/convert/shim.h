// What the converter expects from Linux, for Windows.
#pragma once
#include <algorithm>
#include <direct.h>
#include <stdlib.h>
#include <sys/stat.h>
static inline long long readlink(const char*, char*, size_t) { return -1; }
#define mkdir(path, mode) _mkdir(path)
