/* The renderer only sees immutable snapshots. A zero dimension preserves aspect. */
#pragma once
#include "../game/flight.h"

typedef enum {
#define PICTURE(name, frames) PIC_##name,
#include "../data/pictures.def"
#undef PICTURE
    PIC_COUNT
} Sprite;

typedef struct {
    Sprite sprite;
    int frame;
    float x, y, w, h, pivot_x, pivot_y, angle;
    uint8_t alpha;
} Picture;

typedef struct {
    Picture items[512];
    int count;
    bool overflow;
} View;

void make_view(const Flight *g, View *v);
