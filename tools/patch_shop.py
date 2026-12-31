"""The shop and ad changes, each with its own switch. 1 = that part as in the Flash original; 0 or unset = this
port's way. An unset switch follows BBR_MONEY_BUTTON (1 = all of them as Flash); a set one wins over it.
  BBR_SHOW_MONEY         every GET MORE MONEY! button (shop top bar, some items' description, missions screen)
  BBR_SHOW_ASLOGO        the [adult swim] games button in the shop (its box: winport/win_hidebox.c, same switch)
  BBR_SHOW_TITLE_LINKS   the title screen's Juicy Beast, social and MORE GAMES buttons
  BBR_SHOW_ENDING_LINKS  the ending screen's share and MORE GAMES buttons
  BBR_SHOW_ENDING_AD     the ending screen's advert box and its "play the first episode" picture
  BBR_SOCIAL_REWARDS     the Facebook / Twitter / Google+ buttons in the money popup grey out once used (0: they
                         stay in colour; the reward is paid only once either way)
With the money button hidden, the shop tutorial skips its page 3, whose arrow points at it.
A hidden part is invisible and cannot be clicked.
tools/patch_game.py calls apply(name, text) for each file in FILES (generated C of the game's own code). It takes
a clean file or one patched by the older one-switch version and gives the same text."""
import re

PARTS = {"money": "BBR_SHOW_MONEY", "aslogo": "BBR_SHOW_ASLOGO", "title_links": "BBR_SHOW_TITLE_LINKS",
         "ending_links": "BBR_SHOW_ENDING_LINKS", "ending_ad": "BBR_SHOW_ENDING_AD", "social": "BBR_SOCIAL_REWARDS"}
FLAG = '''#include <stdlib.h>
#include <avm2/avm2_globals.h>
// BBR-SHOP 2: 1 = that part as the Flash game had it. Its own switch wins; unset, BBR_MONEY_BUTTON=1 keeps all.
static int bbr_shop_on(int* on, const char* name)
{
	if (*on < 0)
	{
		const char* v = getenv(name);
		if (v == NULL) v = getenv("BBR_MONEY_BUTTON");
		*on = v != NULL && v[0] == '1';
	}
	return *on;
}
''' + "".join(f'static int bbr_shop_{p}(void) {{ static int on = -1; return bbr_shop_on(&on, "{e}"); }}\n' for p, e in PARTS.items())

# What the one-switch version put in, so that a file it patched can be taken back to clean.
OLD_FLAG = '''#include <stdlib.h>
#include <avm2/avm2_globals.h>
// BBR-SHOP: 1 = the shop as the Flash game had it (BBR_MONEY_BUTTON=1).
static int bbr_money_button(void)
{
	static int on = -1;
	if (on < 0) { const char* v = getenv("BBR_MONEY_BUTTON"); on = v != NULL && v[0] == '1'; }
	return on;
}
'''

def hidden(test, note, target, props):
    return f"\tif (!{test}())   // {note}\n\t{{\n" + "".join(
        f'\t\tavm2_set_public_property(act->ctx, {target}, "{p}", {len(p)}, avm2_bool(false));\n' for p in props) + "\t}\n"

BUTTON = ("BBR-SHOP: not drawn, so not clickable either", "stk[sp - 1]", ("visible", "mouseEnabled"))
PANEL = ("BBR-SHOP (advert box)", "loc[0]", ("visible", "mouseEnabled", "mouseChildren"))

def undo_old(name, text):
    for block in (OLD_FLAG, hidden("bbr_money_button", *BUTTON), hidden("bbr_money_button", *PANEL),
                  "if (bbr_money_button())   // BBR-SHOP\n\t"):
        text = text.replace(block, "")
    text = re.sub(r" \|\| !bbr_money_button\(\)(\) goto op_\d+;)   // BBR-SHOP \(\w+\)", r"\1", text)
    assert "BBR-SHOP" not in text and "bbr_money_button" not in text, f"{name}: old shop patch not fully taken out"
    return text

def swap(name, text, old, new, times=1):
    n = text.count(old)
    assert n == times, f"{name}: {n} of {old[:70]!r}, wanted {times}"
    return text.replace(old, new)

def hide_button(*buttons):   # (part, string number, click function): where it is set, the button is on top of the stack
    def apply(name, text):
        for part, number, click in buttons:
            old = f'\t// 31: PushString str[{number}] "{click}"\n'
            text = swap(name, text, old, hidden(f"bbr_shop_{part}", *BUTTON) + old)
        return text
    return apply

def hide_panel(name, text):   # the results screen's advert box: frame, picture, logo and MORE GAMES button in one clip
    old = "\t// 3: ConstructSuper args=0\n\tsp -= 1; avm2_op_constructsuper(act, stk[sp], &stk[sp + 1], 0);\n"
    return swap(name, text, old, old + hidden("bbr_shop_ending_ad", *PANEL))

def keep_colour(name, text):
    # opening the popup: "already liked / followed / plussed" greys the pair; without the flag, always enable
    for mn, field, op, at in ((228, "likes", 24, 10), (229, "follows", 54, 40), (230, "plusses", 84, 70)):
        head = f"stk[sp - 1], {mn}, &__ic); }}\n\t// {at}: IfFalse -> {op}\n\tsp--; "
        old = head + f"if (!avm2_to_boolean_fast(stk[sp])) goto op_{op};\n"
        new = head + f"if (!avm2_to_boolean_fast(stk[sp]) || !bbr_shop_social()) goto op_{op};   // BBR-SHOP ({field})\n"
        text = swap(name, text, old, new)
    # clicking one of them: pay as before, but do not grey the clicked button
    head = "\t// 52: GetLocal r1\n\tstk[sp++] = loc[1];\n\t// 53: CallProperty mn[209] disable, args=0\n\t"
    call = ("{ static Avm2InlineCache __ic; sp -= 1; stk[sp] = avm2_op_callproperty_ic(act, stk[sp], 209, "
            "&stk[sp + 1], 0, &__ic); sp++; }\n")
    new = head + "if (bbr_shop_social())   // BBR-SHOP\n\t" + call
    return swap(name, text, head + call, new, times=3)

def skip_page(name, text):   # shop_tuto2: a click goes to the next page; page 3 is "get rich", its arrow on the money button
    add = "\t// 6: Add\n\tsp--; stk[sp - 1] = avm2_op_add_fast(act, stk[sp - 1], stk[sp]);\n"
    return swap(name, text, add, add + "\tif (!bbr_shop_money() && avm2_coerce_to_number(act->ctx, stk[sp - 1]) == 3.0) stk[sp - 1] = avm2_integer(4);   // BBR-SHOP\n")

FILES = {
    "RecompiledABC/abc229_methods.c": skip_page,          # the shop's tutorial
    "RecompiledABC/abc147_methods.c": hide_button(("money", 67, "showMoneyScreen"), ("aslogo", 73, "openASwebsite")),   # shop page
    "RecompiledABC/abc128_methods.c": hide_button(("money", 39, "showMoneyScreen")),   # item description (get_more_money_clip)
    "RecompiledABC/abc68_methods.c": keep_colour,        # intrface.FPI
    "RecompiledABC/abc141_methods.c": hide_button(("money", 39, "showMoneyScreen")),   # missions popup
    "RecompiledABC/abc365_methods.c": hide_button(*(("title_links", n, c) for n, c in (   # title screen
        (41, "openJBfacebook_Splash"), (46, "openJBtwitter_Splash"), (48, "openJBwebsite"),
        (50, "openJBgplus_Splash"), (52, "showMoreGames")))),
    "RecompiledABC/abc125_methods.c": hide_button(*(("ending_links", n, c) for n, c in (   # ending screen
        (39, "shareJBfacebook"), (44, "shareJBtwitter"), (48, "showMoreGames")))),
    "RecompiledABC/abc217_methods.c": hide_button(("ending_ad", 39, "clickHomemadePub")),   # its "first episode" picture (adBox2)
    "RecompiledABC/abc123_methods.c": hide_panel,   # RunnerMain_fla.debrief_ads_135
}

def apply(name, text):
    if FLAG[FLAG.index("// BBR-SHOP"):] in text: return text   # BBR-ONCE may stand between it and its includes
    if OLD_FLAG in text: text = undo_old(name, text)
    assert "BBR-SHOP" not in text, f"{name}: a shop patch this version does not know"
    head = '#include "abc_gen.h"\n'
    return FILES[name](name, swap(name, text, head, head + FLAG))
