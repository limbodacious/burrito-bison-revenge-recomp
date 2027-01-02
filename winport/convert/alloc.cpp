// The converter asks for tens of millions of small pieces of memory, and Windows is slow at that. Small ones come from
// lists of freed pieces of the same size. Bigger ones are rounded up to a power of two and kept for later in the same
// way, and the biggest come from Windows each time. Each thread has its own lists.
#include <cstdlib>
#include <new>

namespace
{
	const size_t STEP = 16, SMALL = 1024, BLOCK = 1 << 20, MIDDLE = SMALL / STEP;   // MIDDLE + 11..20: 2 KB to 1 MB
	union Head { size_t size; Head* next; char pad[STEP]; };   // in front of every piece: which list it belongs to, 0 for none
	thread_local Head* spare[MIDDLE + 21];
	thread_local char* block; thread_local size_t left;
}

void* operator new(size_t n)
{
	size_t steps = (n + STEP - 1) / STEP;
	if (!steps) steps = 1;
	if (steps > MIDDLE)
	{
		size_t power = 11;
		while (power < 21 && ((size_t) 1 << power) < n) power++;
		const size_t list = power < 21 ? MIDDLE + power : 0;
		Head* h = spare[list];   // list 0 is always empty
		if (h) spare[list] = h->next;
		else h = (Head*) malloc((list ? (size_t) 1 << power : n) + STEP);
		if (!h) throw std::bad_alloc();
		h->size = list;
		return h + 1;
	}
	Head* h = spare[steps];
	if (h) spare[steps] = h->next;
	else
	{
		size_t need = (steps + 1) * STEP;
		if (left < need)
		{
			block = (char*) malloc(BLOCK);
			if (!block) { left = 0; throw std::bad_alloc(); }
			left = BLOCK;
		}
		h = (Head*) block; block += need; left -= need;
	}
	h->size = steps;
	return h + 1;
}

void operator delete(void* p) noexcept
{
	if (!p) return;
	Head* h = (Head*) p - 1;
	size_t steps = h->size;
	if (!steps) { free(h); return; }
	h->next = spare[steps]; spare[steps] = h;
}

void* operator new[](size_t n) { return operator new(n); }
void operator delete[](void* p) noexcept { operator delete(p); }
void operator delete(void* p, size_t) noexcept { operator delete(p); }
void operator delete[](void* p, size_t) noexcept { operator delete(p); }
