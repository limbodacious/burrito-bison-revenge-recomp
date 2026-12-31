/* Native flight entry point. Commands are edges, never keyboard repeats.
   Focus changes discard held input and elapsed time before resuming. */
#include <SDL3/SDL.h>
#include <SDL3/SDL_main.h>
#include "../render/renderer.h"

static bool run(SDL_Window *window, Painter *p) {
    Flight game;
    View view;
    flight_init(&game);
    bool focused = true, redraw = true;
    unsigned presses = 0;
    Uint64 previous = SDL_GetTicksNS(), budget = 0;
    const Uint64 second = 1000000000;
    for (;;) {
        SDL_Event e;
        while (SDL_PollEvent(&e)) {
            if (e.type == SDL_EVENT_QUIT || e.type == SDL_EVENT_WINDOW_CLOSE_REQUESTED)
                return true;
            if (e.type == SDL_EVENT_WINDOW_FOCUS_LOST ||
                e.type == SDL_EVENT_WINDOW_FOCUS_GAINED) {
                focused = e.type == SDL_EVENT_WINDOW_FOCUS_GAINED;
                presses = 0;
                previous = SDL_GetTicksNS();
                budget = 0;
                redraw = true;
            }
            if (e.type == SDL_EVENT_WINDOW_EXPOSED || e.type == SDL_EVENT_WINDOW_PIXEL_SIZE_CHANGED)
                redraw = true;
            if (!focused) continue;
            if (e.type == SDL_EVENT_KEY_DOWN && !e.key.repeat) {
                if (e.key.key == SDLK_ESCAPE) return true;
                if (e.key.key == SDLK_SPACE || e.key.key == SDLK_RETURN) ++presses;
                if (e.key.key == SDLK_F11 &&
                    !SDL_SetWindowFullscreen(window, !(SDL_GetWindowFlags(window) & SDL_WINDOW_FULLSCREEN)))
                    return false;
            }
            if (e.type == SDL_EVENT_MOUSE_BUTTON_DOWN && e.button.button == SDL_BUTTON_LEFT)
                ++presses;
        }
        Uint64 now = SDL_GetTicksNS();
        if (focused) {
            budget += (now - previous) * FLIGHT_HZ;
            if (budget > 4 * second) budget = 4 * second;
            while (budget >= second) {
                flight_step(&game, presses != 0);
                if (presses) --presses;
                budget -= second;
                redraw = true;
            }
        }
        previous = now;
        if (redraw) {
            make_view(&game, &view);
            if (!present(p, &view)) return false;
            redraw = false;
        }
        if (!focused) SDL_Delay(30);
        else {
            Uint64 remaining = (second - budget) / FLIGHT_HZ;
            Uint64 elapsed = SDL_GetTicksNS() - previous;
            if (remaining > elapsed) SDL_DelayNS(remaining - elapsed);
        }
    }
}

int main(int argc, char **argv) {
    (void)argc;
    (void)argv;
    Painter painter = {0};
    SDL_Window *window = NULL;
    if (SDL_Init(SDL_INIT_VIDEO))
        window = SDL_CreateWindow("Burrito Bison Revenge  |  First Flight", 1280, 720,
                                  SDL_WINDOW_RESIZABLE | SDL_WINDOW_HIGH_PIXEL_DENSITY);
    bool ok = window && prepare(&painter, window) && run(window, &painter);
    if (!ok) SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR, "First Flight", SDL_GetError(), window);
    release(&painter);
    if (window) SDL_DestroyWindow(window);
    SDL_Quit();
    return ok ? 0 : 1;
}
