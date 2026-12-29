"""Gaps in the runtime that are not speed or drawing: saves that a crash cannot spoil, and MovieClip.enabled.
apply(filename, text) -> text, filename being the runtime file's name. It runs after all other patches."""
from pathlib import Path

# --- avm2_display.c ---------------------------------------------------------
# MovieClip had no `enabled`. The game's GenericButton sets it and BuyButton reads it: the write went to a stray
# variable and the read threw, which also dropped the rest of that tick's frame tasks.
DISPLAY = (
    ('\tavm2_builtin_add_getter(ctx, movieclip, "scenes", mc_get_scenes);\n',
     '\tavm2_builtin_add_getter(ctx, movieclip, "scenes", mc_get_scenes);\n'
     '\tadd_getset(ctx, movieclip, "enabled", btn_enabled_get, btn_enabled_set);\n'),
    # The hand cursor reads it where the accessor now keeps it.
    ('\t\tAvm2Value* on = button ? avm2_object_find_dynamic(obj, "__enabled", 9)\n'
     '\t\t                       : avm2_object_find_dynamic(obj, "enabled", 7);\n',
     '\t\tAvm2Value* on = avm2_object_find_dynamic(obj, "__enabled", 9);\n'),
    # The game's hover flash ends by setting a plain colour, 11 ticks after the mouse came over a button. A button
    # clicked before that had just been greyed out (disabled, alpha 0.3) and got its full colour back: it stays grey.
    ('\text->alpha_fixed8 = to_fixed8(avm2_coerce_to_number(ctx, ct->slots[4]));\n',
     '\tconst Avm2Value* on = avm2_object_find_dynamic(text->target, "__enabled", 9);\n'
     '\tif (on == NULL || on->kind != AVM2_VALUE_BOOL || on->u.b || ext->alpha_fixed8 >= 256)\n'
     '\t\text->alpha_fixed8 = to_fixed8(avm2_coerce_to_number(ctx, ct->slots[4]));\n'),
)

# --- avm2_globals.c: links ---------------------------------------------------
# navigateToURL did nothing. Web links open in the browser (win_open_link in winport/win_platform.c).
GLOBALS = (
    ('static Avm2Value net_navigate_to_url_gated(Avm2Activation* act)\n{\n',
     'extern void win_open_link(const char* url, size_t n);\n'
     'static Avm2Value net_navigate_to_url_gated(Avm2Activation* act)\n{\n'),
    ('\tavm2_networking_gate(act->ctx, AVM2_NET_INTERNAL, "navigateToURL", 0);\n',
     '\tavm2_networking_gate(act->ctx, AVM2_NET_INTERNAL, "navigateToURL", 0);\n'
     '\tif (act->argc != 0 && act->args[0].kind == AVM2_VALUE_OBJECT)\n\t{\n'
     '\t\tint found = 0;\n'
     '\t\tAvm2Value u = avm2_get_public_property(act->ctx, act->args[0], "url", 3, &found);\n'
     '\t\tif (found && u.kind != AVM2_VALUE_NULL && u.kind != AVM2_VALUE_UNDEFINED)\n\t\t{\n'
     '\t\t\tconst Avm2String* s = avm2_coerce_to_string(act->ctx, u);\n'
     '\t\t\twin_open_link(s->utf8, s->len);\n\t\t}\n\t}\n'),
)

# --- amf_packet.c: SharedObject files ---------------------------------------
# The file was opened "wb" over the only copy: a crash or power cut then left an empty or half file. The files
# are handled in winport/win_save.c, which also imports a Flash Player save before the first one is read.
PACKET_OLD = r'''unsigned char* amf_so_store_load(const char* key, size_t* out_len)
{
	*out_len = 0;
	char path[2048];
	if (!so_store_path(key, path, sizeof(path))) return NULL;
	FILE* f = fopen(path, "rb");
	if (f == NULL) return NULL;
	AmfBuf b;
	amf_buf_init(&b);
	char chunk[4096];
	size_t got;
	while ((got = fread(chunk, 1, sizeof(chunk), f)) > 0) amf_buf_put(&b, chunk, got);
	fclose(f);
	*out_len = b.len;
	return b.data;
}

int amf_so_store_put(const char* key, const unsigned char* bytes, size_t len)
{
	char path[2048];
	if (!so_store_path(key, path, sizeof(path))) return 0;
	FILE* f = fopen(path, "wb");
	if (f == NULL) return 0;
	size_t put = fwrite(bytes, 1, len, f);
	return (fclose(f) == 0) && put == len;
}

void amf_so_store_remove(const char* key)
{
	char path[2048];
	if (so_store_path(key, path, sizeof(path))) remove(path);
}
'''

PACKET_NEW = r'''extern unsigned char* win_save_load(const char* path, size_t* out_len);
extern int win_save_put(const char* path, const unsigned char* bytes, size_t len);
extern void win_save_remove(const char* path);

unsigned char* amf_so_store_load(const char* key, size_t* out_len)
{
	*out_len = 0;
	char path[2048];
	return so_store_path(key, path, sizeof(path)) ? win_save_load(path, out_len) : NULL;
}

int amf_so_store_put(const char* key, const unsigned char* bytes, size_t len)
{
	char path[2048];
	return so_store_path(key, path, sizeof(path)) && win_save_put(path, bytes, len);
}

void amf_so_store_remove(const char* key)
{
	char path[2048];
	if (so_store_path(key, path, sizeof(path))) win_save_remove(path);
}
'''

PACKET = ((PACKET_OLD, PACKET_NEW),)

EDITS = {"avm2_display.c": DISPLAY, "amf_packet.c": PACKET, "avm2_globals.c": GLOBALS}


def apply(filename, text):
    name = Path(filename).name
    for old, new in EDITS.get(name, ()):
        n = text.count(old)
        assert n == 1, f"patch_gaps: {name}: expected 1 of {old[:60]!r}, found {n}"
        text = text.replace(old, new)
    return text
