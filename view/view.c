/* Copy one flight instant into drawing order. Each tile owns its left edge. */
#include "view.h"
#include <math.h>

static void put(View *v, Picture p) {
    if (v->count == sizeof(v->items) / sizeof(v->items[0])) v->overflow = true;
    else v->items[v->count++] = p;
}

static void centered(View *v, Sprite id, int frame, float x, float y, float width,
                     float height, float angle, int opacity) {
    put(v, (Picture){id, frame, x, y, width, height, .5f, .5f, angle, opacity});
}

static void layer(View *v, Sprite id, int frame, double scroll, float bottom,
                  float width, float height) {
    if (bottom - height > 540) return;
    double origin = -fmod(scroll, width);
    int edge = (int)round(origin);
    for (int i = 1; edge < 960; ++i) {
        int next = (int)round(origin + i * width);
        put(v, (Picture){id, frame, edge, roundf(bottom), next - edge, height, 0, 1, 0, 255});
        edge = next;
    }
}

static void world(const Flight *g, View *v, float cx, float floor, float scale) {
    float offset = g->x * scale;
    bool desert = g->x > 3900;
    layer(v, PIC_clouds, 0, offset * .06, 275 + g->camera_height * .18, 1290, 355);
    layer(v, desert ? PIC_hills : PIC_city, 0, offset * .18, floor + 6,
          1470 * scale, (desert ? 255 : 475) * scale);
    layer(v, desert ? PIC_desert : PIC_stands, 0, offset * .39, floor + 6,
          1520 * scale, (desert ? 385 : 498) * scale);
    layer(v, PIC_ground, desert, offset, floor + 146 * scale, 1320 * scale, 148 * scale);
    if (offset < 1150) {
        float ring_x = cx - offset;
        centered(v, PIC_ring, 0, ring_x + 135 * scale, floor - 61 * scale,
                 835 * scale, 167 * scale, 0, 255);
        if (!g->perfect || g->age < 20)
            centered(v, PIC_cookie, 0, ring_x + 325 * scale, floor - 136 * scale,
                     155 * scale, 0, 0, 255);
    }
    static const int burst_frames[] = {0,0,1,2,3,4,5,5,6,6,7,7,7,7,7,7,7};
    for (int i = 0; i < CROWD; ++i) {
        const Gummy *enemy = &g->crowd[i];
        float x = cx + (enemy->x - g->x) * scale;
        if (!enemy->id || x < -90 || x > 1050) continue;
        if (enemy->pop) {
            int age = enemy->pop - 1;
            centered(v, PIC_burst, burst_frames[age], x, floor - 46 * scale,
                     115 * scale, 0, 0, 255 - age * 12);
            centered(v, PIC_coin, 0, x, floor - (88 + age * 5) * scale,
                     29 * scale, 0, 0, 255 - age * 10);
        } else {
            put(v, (Picture){PIC_run, enemy->frame, x, floor + 3 * scale,
                            0, 88 * scale, .5f, 1, 0, 255});
        }
    }
    if (g->dust)
        centered(v, PIC_puff, 10 - g->dust, cx + (g->impact_x - g->x) * scale,
                 floor - 15 * scale, 153 * scale, 0, 0, 255);
}

static void hero(const Flight *g, View *v, float x, float y, float scale) {
    if (g->phase == AIM) {
        centered(v, PIC_ready, g->age % 5, x, y, 132, 0, 0, 255);
    } else if (g->phase == SKID || g->phase == REST) {
        centered(v, PIC_land, 0, x, y, 137 * scale, 84 * scale, 0, 255);
    } else if (g->diving) {
        for (int i = 0; i < 2; ++i)
            centered(v, PIC_flame, (g->age / 2) % 2, x - (17 + i * 32) * scale,
                     y - 70 * scale, 105 * scale, 0, -90, 255);
        centered(v, PIC_dive, g->age % 2, x, y, 140 * scale, 0, 0, 255);
    } else if (g->age < 8) {
        centered(v, PIC_launch, g->age, x, y, 123 * scale, 0, 0, 255);
    } else if (g->dust) {
        centered(v, PIC_hurt, g->pose % 3, x, y, 111 * scale, 0, 0, 255);
    } else {
        centered(v, PIC_pose, g->pose, x, y, 115 * scale, 0,
                 atan2(g->vy, g->speed) * 21, 255);
    }
}

static void digits(View *v, int value, float right, float y) {
    do {
        centered(v, PIC_digit, value % 10, right, y, 0, 30, 0, 255);
        right -= 17;
    } while ((value /= 10));
}

static void hud(const Flight *g, View *v) {
    centered(v, PIC_coin, 0, 34, 36, 34, 0, 0, 255);
    digits(v, g->coins, 124, 36);
    centered(v, PIC_plate, 0, 862, 36, 150, 44, 0, 255);
    digits(v, (int)(g->x * .01), 886, 36);
    centered(v, PIC_metre, 0, 910, 36, 0, 29, 0, 255);
    if (g->phase == AIM) {
        float x = 702, y = 188;
        centered(v, PIC_meter, 0, x, y - 58, 179, 280, 0, 255);
        centered(v, PIC_target, 0, x, y, 152, 152, 0, 255);
        put(v, (Picture){PIC_needle, 0, x, y, 16, 62, .5f, .875f, g->meter, 255});
        centered(v, PIC_hub, 0, x, y, 33, 0, 0, 255);
        centered(v, PIC_start, 0, 480, 498, 380, 0, 0, 255);
    } else if (g->phase == REST) {
        centered(v, PIC_retry, 0, 480, 498, 360, 0, 0, 255);
    } else if (g->phase == AIR) {
        bool available = g->charge >= CHARGE && !g->cooldown && !g->diving &&
                         (!g->perfect || g->age > 20);
        centered(v, PIC_rocket, 0, 38, 97, 45, 0, 0, available ? 255 : 80);
        if (g->perfect && g->age <= 39)
            centered(v, PIC_perfect, 0, 480, 87, 207, 0, -6, 255);
        if (available && g->age < 130)
            centered(v, PIC_stomp, 0, 480, 498, 305, 0, 0, 255);
    }
}

void make_view(const Flight *g, View *v) {
    v->count = 0;
    v->overflow = false;
    float x = 275;
    float floor = 431 + g->camera_height;
    world(g, v, x, floor, g->zoom);
    hero(g, v, x, floor - g->height * g->zoom, g->zoom);
    hud(g, v);
}
