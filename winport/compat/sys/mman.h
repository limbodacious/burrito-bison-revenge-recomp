#pragma once
#include <stddef.h>
#define PROT_READ 1
#define PROT_WRITE 2
#define MAP_PRIVATE 2
#define MAP_ANONYMOUS 32
#define MAP_FAILED ((void*) -1)
void* mmap(void* at, size_t size, int prot, int flags, int fd, long long off);
int munmap(void* p, size_t size);
