"""Mid-flight stalls, measurement only: one line for every save written, with the time it held the game up.
The game saves in the middle of a flight (an achievement or mission is completed) and the write waits for the disk.
A [save] line right before a [slow] line says that is where the frame's time went.
apply(rel, text) goes after patch_gaps.apply in tools/patch_win.py."""

STEPS = [
    ("#include <string.h>\n", "#include <string.h>\n#include <time.h>\n"),
    ("int amf_so_store_put(const char* key, const unsigned char* bytes, size_t len)\n{\n\tchar path[2048]",
     "static int so_put_now(const char* key, const unsigned char* bytes, size_t len)\n{\n\tchar path[2048]"),
    ("void amf_so_store_remove(const char* key)\n{",
     """int amf_so_store_put(const char* key, const unsigned char* bytes, size_t len)
{
	struct timespec from, to;
	timespec_get(&from, TIME_UTC);
	const int ok = so_put_now(key, bytes, len);
	timespec_get(&to, TIME_UTC);
	fprintf(stderr, "[save] %.0f ms, %u bytes\\n", (double) (to.tv_sec - from.tv_sec) * 1000.0 + (double) (to.tv_nsec - from.tv_nsec) / 1e6, (unsigned) len);
	return ok;
}

void amf_so_store_remove(const char* key)
{"""),
]

def apply(rel, t):
    if rel != "src/amf_packet.c": return t
    for old, new in STEPS:
        n = t.count(old)
        assert n == 1, f"patch_flight: {n} of {old[:60]!r}"
        t = t.replace(old, new)
    return t
