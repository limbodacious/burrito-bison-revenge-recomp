"""Speed changes to hot paths of the runtime (not display, events, memory cleanup, sound or drawing).
apply(filename, text) -> text, filename being the runtime file's name. patch_win.py calls it on what it writes."""

# Reading or writing a Vector element by number (list[i]) made a new string of the index, parsed it back into
# a number and, ahead of that, ran tests that can only answer no for a Vector. The game's collision loops do this
# every frame. Both shortcuts take exactly the values the long way turns back into the same index.
IS_VECTOR_INDEX = """	if (recv.kind == AVM2_VALUE_OBJECT && recv.u.obj != NULL
	    && recv.u.obj->kind == AVM2_OBJ_VECTOR)
	{
		uint32_t vi;
		if (avm2_value_as_index(name_val, &vi)
		    && (interp || avm2_mn_has_public_ns(act->file->data, mn_idx)))
		{
"""

# An index past the end falls through, so the long way raises its own error.
GET = IS_VECTOR_INDEX + """			Avm2VectorExt* ext = avm2_vector_ext(recv.u.obj);
			if (vi < ext->length) return ext->elems[vi];
		}
	}
"""

# The long way ends in this same call for every index, in range or not.
SET = IS_VECTOR_INDEX + """			avm2_vector_set_index(ctx, recv.u.obj, vi, value);
			return;
		}
	}
"""

# file -> (text that must appear exactly once, what goes right after it)
AFTER = {
    "avm2_ops.c": (
        ("""                                  Avm2Value name_val, int interp)
{
	recv = unbox_scope_prim(recv);
	Avm2Context* ctx = act->ctx;
	(void) mn_idx;
""", GET),
        ("""                                 int allow_const)
{
	Avm2Context* ctx = act->ctx;
""", SET),
    ),
}

def apply(filename, text):
    for anchor, add in AFTER.get(filename, ()):
        n = text.count(anchor)
        assert n == 1, f"{filename}: expected 1 of {anchor[:60]!r}, found {n}"
        text = text.replace(anchor, anchor + add)
    return text
