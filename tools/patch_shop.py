"""Two shop changes, both undone by running with BBR_MONEY_BUTTON=1:
  - every GET MORE MONEY! button (shop top bar, some items' description, missions screen), the [adult swim] games
    logo in the shop, the Juicy Beast, social and MORE GAMES buttons on the title and ending screens, and the ending
    screen's "play the first episode" picture are invisible and cannot be clicked. The box behind the shop's logo is drawn by winport/win_hidebox.c, which reads the same switch.
  - the Facebook / Twitter / Google+ buttons in the money popup no longer grey out once used. The reward is
    still paid only once.
tools/patch_game.py calls apply(name, text) for each file in FILES (generated C of the game's own code)."""

FLAG = '''#include <stdlib.h>
#include <avm2/avm2_globals.h>
// BBR-SHOP: 1 = the shop as the Flash game had it (BBR_MONEY_BUTTON=1).
static int bbr_money_button(void)
{
	static int on = -1;
	if (on < 0) { const char* v = getenv("BBR_MONEY_BUTTON"); on = v != NULL && v[0] == '1'; }
	return on;
}
'''

def swap(name, text, old, new, times=1):
    n = text.count(old)
    assert n == times, f"{name}: {n} of {old[:70]!r}, wanted {times}"
    return text.replace(old, new)

def hide_button(*buttons):   # (string number, click function): where it is set, the button is on top of the stack
    def apply(name, text):
        for number, click in buttons:
            old = f'\t// 31: PushString str[{number}] "{click}"\n'
            new = ('\tif (!bbr_money_button())   // BBR-SHOP: not drawn, so not clickable either\n\t{\n'
                   '\t\tavm2_set_public_property(act->ctx, stk[sp - 1], "visible", 7, avm2_bool(false));\n'
                   '\t\tavm2_set_public_property(act->ctx, stk[sp - 1], "mouseEnabled", 12, avm2_bool(false));\n'
                   '\t}\n' + old)
            if new not in text: text = swap(name, text, old, new)
        return text
    return apply

def keep_colour(name, text):
    if "BBR-SHOP (likes)" in text: return text
    # opening the popup: "already liked / followed / plussed" greys the pair; without the flag, always enable
    for mn, field, op, at in ((228, "likes", 24, 10), (229, "follows", 54, 40), (230, "plusses", 84, 70)):
        head = f"stk[sp - 1], {mn}, &__ic); }}\n\t// {at}: IfFalse -> {op}\n\tsp--; "
        old = head + f"if (!avm2_to_boolean_fast(stk[sp])) goto op_{op};\n"
        new = head + f"if (!avm2_to_boolean_fast(stk[sp]) || !bbr_money_button()) goto op_{op};   // BBR-SHOP ({field})\n"
        text = swap(name, text, old, new)
    # clicking one of them: pay as before, but do not grey the clicked button
    head = "\t// 52: GetLocal r1\n\tstk[sp++] = loc[1];\n\t// 53: CallProperty mn[209] disable, args=0\n\t"
    call = ("{ static Avm2InlineCache __ic; sp -= 1; stk[sp] = avm2_op_callproperty_ic(act, stk[sp], 209, "
            "&stk[sp + 1], 0, &__ic); sp++; }\n")
    new = head + "if (bbr_money_button())   // BBR-SHOP\n\t" + call
    return swap(name, text, head + call, new, times=3)

FILES = {
    "RecompiledABC/abc147_methods.c": hide_button((67, "showMoneyScreen"), (73, "openASwebsite")),   # shop page
    "RecompiledABC/abc128_methods.c": hide_button((39, "showMoneyScreen")),   # item description (get_more_money_clip)
    "RecompiledABC/abc68_methods.c": keep_colour,        # intrface.FPI
    "RecompiledABC/abc141_methods.c": hide_button((39, "showMoneyScreen")),   # missions popup
    "RecompiledABC/abc365_methods.c": hide_button((41, "openJBfacebook_Splash"), (46, "openJBtwitter_Splash"),   # title screen
                                                  (48, "openJBwebsite"), (50, "openJBgplus_Splash"),
                                                  (52, "showMoreGames")),
    "RecompiledABC/abc125_methods.c": hide_button((39, "shareJBfacebook"), (44, "shareJBtwitter"),   # ending screen
                                                  (48, "showMoreGames")),
    "RecompiledABC/abc217_methods.c": hide_button((39, "clickHomemadePub")),   # ending screen's "first episode" picture (adBox2)
    "RecompiledABC/abc123_methods.c": hide_button((39, "openASwebsite"), (44, "showMoreGames")),   # ending screen's ad panel
}

def apply(name, text):
    head = '#include "abc_gen.h"\n'
    if FLAG not in text: text = swap(name, text, head, head + FLAG)
    return FILES[name](name, text)
