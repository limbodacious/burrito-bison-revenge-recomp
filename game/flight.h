/* Fixed-step flight. Distances in Flash pixels, height measured up from the ground. */
#pragma once
#include <stdbool.h>
#include <stdint.h>

enum { FLIGHT_HZ = 45, CROWD = 44, CHARGE = 100 };
typedef enum { AIM, AIR, SKID, REST } Phase;

typedef struct {
    uint32_t id;
    double x, speed;
    int frame, pop;
} Gummy;

typedef struct {
    Phase phase;
    double x, height, speed, vy, meter, acceleration;
    double camera_height, zoom, next_spawn, impact_x;
    uint32_t random, next_id;
    int age, pose, power, charge, cooldown, hits, coins, dust;
    bool diving, perfect;
    Gummy crowd[CROWD];
} Flight;

void flight_init(Flight *game);
void flight_step(Flight *game, bool press);
