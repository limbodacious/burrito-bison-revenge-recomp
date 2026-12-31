/* SDL3 atlas renderer. Coordinates in the index have a top-left origin. */
#include "renderer.h"
#include <stdio.h>
#include <string.h>

static const struct { const char *name; int count; } catalog[] = {
#define PICTURE(name, frames) {#name, frames},
#include "../data/pictures.def"
#undef PICTURE
};

static void *read_local(const char *name, size_t *size) {
    const char *root = SDL_GetBasePath();
    if (!root) return NULL;
    char *path = NULL;
    if (SDL_asprintf(&path, "%s%s", root, name) < 0) return NULL;
    void *data = SDL_LoadFile(path, size);
    SDL_free(path);
    return data;
}

static bool read_index(Painter *p, char *text) {
    char art_id[17];
    char *line = strtok(text, "\n");
    if (!line || sscanf(line, "BBR1 %16[0123456789abcdef]", art_id) != 1 ||
        strlen(art_id) != 16)
        return SDL_SetError("Invalid flight art index");
    while ((line = strtok(NULL, "\n"))) {
        char name[32];
        int frame, x, y, w, h;
        if (sscanf(line, "%31s%d%d%d%d%d", name, &frame, &x, &y, &w, &h) != 6)
            return SDL_SetError("Invalid atlas row");
        int id = 0;
        while (id < PIC_COUNT && strcmp(catalog[id].name, name)) ++id;
        if (id == PIC_COUNT || frame < 0 || frame >= catalog[id].count ||
            frame >= 22 || x < 0 || y < 0 || w <= 0 || h <= 0 ||
            x > p->sheet->w - w || y > p->sheet->h - h || p->tiles[id][frame].w)
            return SDL_SetError("Invalid sprite %s frame %d", name, frame);
        p->tiles[id][frame] = (SDL_FRect){x,y,w,h};
    }
    for (int id = 0; id < PIC_COUNT; ++id)
        for (int f = 0; f < catalog[id].count; ++f)
            if (!p->tiles[id][f].w)
                return SDL_SetError("Missing sprite %s frame %d", catalog[id].name, f);
    return true;
}

bool prepare(Painter *p, SDL_Window *window) {
    p->renderer = SDL_CreateRenderer(window, NULL);
    if (!p->renderer ||
        !SDL_SetRenderLogicalPresentation(p->renderer, 960, 540,
                                          SDL_LOGICAL_PRESENTATION_LETTERBOX))
        return false;
    size_t size;
    void *bmp = read_local("atlas.bmp", &size);
    if (!bmp) return false;
    SDL_IOStream *input = SDL_IOFromConstMem(bmp, size);
    SDL_Surface *surface = input ? SDL_LoadBMP_IO(input, true) : NULL;
    SDL_free(bmp);
    if (!surface) return false;
    p->sheet = SDL_CreateTextureFromSurface(p->renderer, surface);
    SDL_DestroySurface(surface);
    if (!p->sheet || !SDL_SetTextureBlendMode(p->sheet, SDL_BLENDMODE_BLEND) ||
        !SDL_SetTextureScaleMode(p->sheet, SDL_SCALEMODE_LINEAR)) return false;
    char *text = read_local("atlas.txt", &size);
    if (!text) return false;
    bool ok = read_index(p, text);
    SDL_free(text);
    return ok;
}

bool present(const Painter *p, const View *v) {
    if (v->overflow) return SDL_SetError("Flight picture list overflow");
    if (!SDL_SetRenderDrawColor(p->renderer, 154, 216, 247, 255) ||
        !SDL_RenderClear(p->renderer)) return false;
    int opacity = -1;
    for (int i = 0; i < v->count; ++i) {
        const Picture *s = &v->items[i];
        if ((unsigned)s->sprite >= PIC_COUNT || (unsigned)s->frame >= (unsigned)catalog[s->sprite].count)
            return SDL_SetError("Invalid pose %d frame %d", s->sprite, s->frame);
        const SDL_FRect *src = &p->tiles[s->sprite][s->frame];
        float w = s->w ? s->w : s->h * src->w / src->h;
        float h = s->h ? s->h : s->w * src->h / src->w;
        SDL_FPoint pivot = {s->pivot_x * w, s->pivot_y * h};
        SDL_FRect dst = {s->x - pivot.x, s->y - pivot.y, w, h};
        if (opacity != s->alpha) {
            if (!SDL_SetTextureAlphaMod(p->sheet, s->alpha)) return false;
            opacity = s->alpha;
        }
        if (!SDL_RenderTextureRotated(p->renderer, p->sheet, src, &dst,
                                      s->angle, &pivot, SDL_FLIP_NONE)) return false;
    }
    return SDL_RenderPresent(p->renderer);
}

void release(Painter *p) {
    if (p->sheet) SDL_DestroyTexture(p->sheet);
    if (p->renderer) SDL_DestroyRenderer(p->renderer);
}
