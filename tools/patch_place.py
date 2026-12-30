"""Popup text in the wrong place: a direct jump (gotoAndStop/gotoAndPlay) must keep what
earlier tags set at a depth. A "replace" tag (new character, no matrix) means "keep the old
position"; run_goto kept only that last tag, so the object was built at 0,0, full size.
On unless BBR_POPUPFIX=0 (it also ends the chubby gummy's arrow jumping to frame 9 of 100). Changes only build/win/patched/avm2_display.c; runs last.

Same merge as Ruffle's GotoPlaceObject::merge (core/src/display_object/movie_clip.rs):
every later tag at a depth is laid over the earlier ones, field by field. That also ends
the old limit of 8 moves per depth, after which later moves were silently dropped."""

REL = "avm2_display.c"
MARK = "bbr_popupfix"

HELPERS = r'''// Unless BBR_POPUPFIX=0, a goto lays every later tag at a depth over the earlier ones
// (Ruffle GotoPlaceObject::merge), so a replace with no matrix keeps position and size.
static int bbr_popupfix(void)
{
	static int on = -1;
	if (on < 0) { const char* e = getenv("BBR_POPUPFIX"); on = e == NULL || e[0] != '0'; }
	return on;
}

// Name and clip depth stay those of the first tag; only the first placement sets them.
static void bbr_fold_place(Avm2TimelineOp* to, const Avm2TimelineOp* m)
{
	if (m->flags & AVM2_TLF_HAS_CHAR) to->char_id = m->char_id;
	if (m->flags & AVM2_TLF_HAS_MATRIX)
	{
		to->mtx_a = m->mtx_a; to->mtx_b = m->mtx_b; to->mtx_c = m->mtx_c; to->mtx_d = m->mtx_d;
		to->mtx_tx = m->mtx_tx; to->mtx_ty = m->mtx_ty;
	}
	if (m->flags & AVM2_TLF_HAS_CXFORM)
		for (int k = 0; k < 4; k++) { to->cx_mult[k] = m->cx_mult[k]; to->cx_add[k] = m->cx_add[k]; }
	if (m->flags & AVM2_TLF_HAS_RATIO) to->ratio = m->ratio;
	if (m->flags & AVM2_TLF_HAS_BLEND) to->blend_mode = m->blend_mode;
	if (m->flags & AVM2_TLF_HAS_CACHE) to->bitmap_cache = m->bitmap_cache;
	if (m->flags & AVM2_TLF_HAS_VISIBLE) to->visible = m->visible;
	if (m->flags & AVM2_TLF_HAS_FILTERS) { to->filter_count = m->filter_count; to->filters = m->filters; }
	to->flags |= m->flags & (AVM2_TLF_HAS_MATRIX | AVM2_TLF_HAS_CXFORM | AVM2_TLF_HAS_RATIO
		| AVM2_TLF_HAS_BLEND | AVM2_TLF_HAS_CACHE | AVM2_TLF_HAS_VISIBLE | AVM2_TLF_HAS_FILTERS);
}

'''

# (anchor, replacement), each anchor exactly once
EDITS = [
    # `sum` shares room with mods[]: with the fix on nothing goes into mods, and the
    # 128-entry array stays about as big on the stack (gotos can nest)
    ("	const Avm2TimelineOp* mods[8];  // subsequent modify ops (matrix updates)\n",
     "	union {\n"
     "	const Avm2TimelineOp* mods[8];  // subsequent modify ops (matrix updates)\n"
     "	Avm2TimelineOp sum;     // bbr_popupfix: every tag so far, when `folded`\n"
     "	};\n"
     "	int folded;\n"),
    ("} GotoCmd;\n", "} GotoCmd;\n\n" + HELPERS),
    ("			if (op->flags & AVM2_TLF_HAS_CHAR)\n			{\n				if (cmd == NULL)\n",
     "			// Fold into the command; a fresh (non-move) place still starts over.\n"
     "			if (cmd != NULL && bbr_popupfix()\n"
     "			    && (op->flags & (AVM2_TLF_HAS_CHAR | AVM2_TLF_MOVE)) != AVM2_TLF_HAS_CHAR)\n"
     "			{\n"
     "				if (!cmd->folded) { cmd->sum = *cmd->place; cmd->folded = 1; }\n"
     "				bbr_fold_place(&cmd->sum, op);\n"
     "				if (op->flags & AVM2_TLF_HAS_CHAR) { cmd->frame = f; cmd->index = op_index; }\n"
     "				continue;\n"
     "			}\n"
     "			if (op->flags & AVM2_TLF_HAS_CHAR)\n			{\n				if (cmd == NULL)\n"),
    ("				cmd->place = op;\n				cmd->frame = f;\n",
     "				cmd->place = op;\n				cmd->folded = 0;\n				cmd->frame = f;\n"),
    # pointers into cmds[] only once removals have stopped shifting it
    ("	// The playhead lands on the target BEFORE the removal/materialize\n",
     "	for (uint32_t k = 0; k < cmd_count; k++)\n"
     "		if (cmds[k].folded) cmds[k].place = &cmds[k].sum;\n\n"
     "	// The playhead lands on the target BEFORE the removal/materialize\n"),
]


def apply(rel, text):
    if rel.replace("\\", "/").split("/")[-1] != REL or MARK in text:
        return text
    for old, new in EDITS:
        n = text.count(old)
        assert n == 1, f"patch_place: anchor found {n} times, wanted 1: {old[:60]!r}"
        text = text.replace(old, new)
    return text
