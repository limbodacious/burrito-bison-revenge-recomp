/* The ordinary, unupgraded launch and ground enemies. No wall clock or rendering.
   Advance exactly once per tick, including when presentation misses a frame. */
#include "flight.h"
#include <math.h>

static double sample(Flight *g) {
    g->random = 1664525u * g->random + 1013904223u;
    return g->random / 4294967296.0;
}

void flight_init(Flight *g) {
    *g = (Flight){.phase = AIM, .height = 122, .charge = CHARGE,
                  .zoom = 1, .random = 0xb1501234u};
    g->meter = floor(sample(g) * 10) * 15;
}

static void spawn(Flight *g, Gummy *enemy, double x) {
    double pace = fmax(g->speed * .4, g->speed - 35);
    *enemy = (Gummy){.id = ++g->next_id, .x = x,
                     .speed = fmax(4, pace - 5 + sample(g) * 5),
                     .frame = (int)(sample(g) * 22)};
}

static void launch(Flight *g) {
    double error = fmin(g->meter, 360 - g->meter);
    g->perfect = error < 15;
    double force = g->perfect ? 1.2 : (180 - error) / 180;
    g->power = (int)fmax(14, 75 * .8 * force + 75 * .2);
    g->speed = g->perfect ? 18 : g->power;
    g->vy = g->perfect ? -17 : fmax(-40, -10 - .84 * g->power);
    g->age = 0;
    g->phase = AIR;
    for (int i = 0; i < CROWD; ++i) {
        double x = 1000 + 6000 * sample(g);
        spawn(g, &g->crowd[i], x);
    }
    g->next_spawn = 7000;
}

/* Intersect the moving attack and weak clips over this entire tick, including
   the descent through the top of a gummy between two displayed poses. */
static bool contact(const Flight *g, const Gummy *enemy, double last_height) {
    if (!enemy->id || enemy->pop || g->vy <= 0) return false;
    double half_width = (g->diving ? 65 : 30) + 28;
    double reach = (g->diving ? 39 : 45) + 35;
    double dy = last_height - g->height;
    double near = fmax(0, (last_height - 43 - reach) / dy);
    double far = fmin(1, (last_height - 43 + reach) / dy);
    if (near > far) return false;
    double dx = g->speed - enemy->speed;
    double before = g->x - enemy->x - dx;
    double start = before + near * dx, end = before + far * dx;
    return fmin(start, end) <= half_width && fmax(start, end) >= -half_width;
}

static void bounce(Flight *g, bool gummy) {
    double down = g->vy > 50 ? 50 + (g->vy - 50) / 2 : g->vy;
    double velocity = gummy ? fmax(-200, -.7 * down - 4.5)
                            : fmin(-17, fmax(-80, -.7 * down));
    g->vy = velocity * (4 + (g->speed + 100) / 400) / 5;
    if (g->diving) g->vy *= .94;
    g->diving = false;
    g->pose = (g->pose + 1 + (int)(5 * sample(g))) % 6;
}

static void move_crowd(Flight *g, double last_height) {
    int hits = 0;
    /* All live weak clips are opaque, have different parents and appear once.
       Process their channel backwards before the ground channel. */
    for (int i = CROWD - 1; i >= 0; --i) {
        Gummy *enemy = &g->crowd[i];
        if (!enemy->id) continue;
        if (enemy->pop) {
            if (++enemy->pop > 17) enemy->id = 0;
            continue;
        }
        enemy->x += enemy->speed;
        enemy->frame = (enemy->frame + 1) % 22;
        if (enemy->x < g->x - 950 || enemy->x > g->x + 8500) {
            enemy->id = 0;
        } else if (contact(g, enemy, last_height)) {
            enemy->pop = 1;
            g->hits++;
            g->coins += (int)((14 + 14 * g->speed / 100) / 2);
            g->charge = (int)fmin(CHARGE, g->charge + 10);
            ++hits;
        }
    }
    if (hits) {
        if (!g->diving) g->speed = fmax(10, g->speed - 3 * hits);
        g->height = fmax(70, g->height);
        bounce(g, true);
    }
    /* Recycle only after all pairs have been examined. */
    for (int i = 0; i < CROWD && g->next_spawn < g->x + 2500; ++i) {
        if (g->crowd[i].id) continue;
        g->next_spawn = fmax(g->next_spawn, g->x + 1500) + 140 + sample(g) * 290;
        spawn(g, &g->crowd[i], g->next_spawn);
    }
}

static void land(Flight *g) {
    g->height = 42;
    g->dust = 10;
    g->impact_x = g->x;
    if (!g->diving) {
        double added = g->speed - 10;
        g->speed = 10 + fmax(0, added - (added / .89 - added + 12 - .89 * 12));
    }
    if (g->speed <= 10 && !g->diving) {
        g->phase = SKID;
        g->age = 0;
        g->vy = 0;
    } else {
        bounce(g, false);
    }
}

void flight_step(Flight *g, bool press) {
    if (g->phase == REST) {
        if (press) flight_init(g);
        return;
    }
    ++g->age;
    if (g->phase == AIM) {
        if (press) launch(g);
        else {
            g->acceleration = fmin(17, g->acceleration + .4);
            g->meter = fmod(g->meter + g->acceleration, 360);
        }
        return;
    }
    if (g->dust) --g->dust;
    if (g->phase == SKID) {
        g->x += g->speed;
        g->speed = fmax(0, g->speed - .45);
        if (!g->speed) {
            g->phase = REST;
            g->age = 0;
        }
        return;
    }
    if (g->perfect && g->age == 20) {
        g->speed = 10 + g->power;
        g->vy = fmax(-50, -16 - g->speed * .88);
    }
    if (g->cooldown) --g->cooldown;
    if (press && !g->diving && !g->cooldown && g->charge >= CHARGE &&
        (!g->perfect || g->age > 20)) {
        g->diving = true;
        g->charge -= CHARGE;
        g->cooldown = 25;
        g->vy = fmax(g->vy, 30) + 10;
    }
    double last_height = g->height;
    g->x += g->speed;
    g->vy = g->vy * .9995 + 1.05;
    g->height -= g->vy;
    move_crowd(g, last_height);
    if (g->height <= 42 && g->vy >= 0) land(g);
    g->zoom += (fmax(.58, 1 - g->height * .0006) - g->zoom) * .16;
    g->camera_height = fmax(0, g->height * g->zoom - 285);
}
