// Windows sound output: SDL3 asks for samples on its own thread and the runtime mixes them.
// BBR_AUDIO=1 prints the loudest sample each second; BBR_MUTE=1 keeps the speakers quiet (for tests).
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL3/SDL.h>
#include <audio/audio.h>
#include <libswf/swf.h>

static SWFAppContext* g_app;
static SDL_AudioStream* g_stream;
static SDL_Mutex* g_lock;   // the game thread changes sounds while the audio thread mixes them

int bbr_audio_lock(void)
{
	if (g_lock == NULL) g_lock = SDL_CreateMutex();   // first taken before the audio thread exists
	SDL_LockMutex(g_lock);
	return 0;
}
void bbr_audio_unlock(int* unused) { (void) unused; SDL_UnlockMutex(g_lock); }

static void report(const float* buf, int frames)
{
	static int on = -1, seen;
	static float peak;
	if (on < 0) on = getenv("BBR_AUDIO") != NULL;
	if (!on) return;
	for (int i = 0; i < frames * 2; i++) { float v = buf[i] < 0 ? -buf[i] : buf[i]; if (v > peak) peak = v; }
	seen += frames;
	if (seen >= 44100) { fprintf(stderr, "[audio] peak %.3f\n", peak); seen = 0; peak = 0; }
}

static void SDLCALL pull(void* unused, SDL_AudioStream* s, int need, int total)
{
	(void) unused; (void) total;
	static float buf[1024 * 2];
	while (need > 0)
	{
		int frames = need / (int) (2 * sizeof(float));
		if (frames > 1024) frames = 1024;
		if (frames < 1) frames = 1;
		bbr_audio_lock();
		if (g_app->audio_ctx != NULL) audio_mix((AudioContext*) g_app->audio_ctx, buf, (size_t) frames, 2, 44100);
		else memset(buf, 0, (size_t) frames * 2 * sizeof(float));
		bbr_audio_unlock(NULL);
		report(buf, frames);
		SDL_PutAudioStreamData(s, buf, frames * (int) (2 * sizeof(float)));
		need -= frames * (int) (2 * sizeof(float));
	}
}

// Decodes every sound ahead of its first use (tools/patch_sound.py), so that no screen waits for one.
int bbr_sound_warm(SWFAppContext* app_context, size_t i);
static SDL_Thread* g_warm;
static SDL_Thread* g_silent;
static SDL_AtomicInt g_quit;
static int SDLCALL warm(void* unused)
{
	(void) unused;
	SDL_SetCurrentThreadPriority(SDL_THREAD_PRIORITY_LOW);   // the game comes first
	size_t next = 0;
	while (!SDL_GetAtomicInt(&g_quit))
		if (bbr_sound_warm(g_app, next)) next++;
		else SDL_Delay(100);   // the game has not listed its sounds yet, or all are done
	return 0;
}

// Without a sound device nothing asks for samples, so no sound would ever end, and the game takes a sound
// off its list (25 at most) only then. Mix at the real speed and throw the samples away.
static int SDLCALL silent(void* unused)
{
	(void) unused;
	static float buf[441 * 2];   // 10 ms
	const Uint64 start = SDL_GetTicks();
	for (Uint64 done = 0; !SDL_GetAtomicInt(&g_quit); SDL_Delay(10))
		for (const Uint64 due = (SDL_GetTicks() - start) / 10; done < due; done++)
		{
			bbr_audio_lock();
			if (g_app->audio_ctx != NULL) audio_mix((AudioContext*) g_app->audio_ctx, buf, 441, 2, 44100);
			bbr_audio_unlock(NULL);
		}
	return 0;
}

void audio_output_init(SWFAppContext* app_context)
{
	g_app = app_context;
	if (g_stream != NULL || g_silent != NULL) return;
	bbr_audio_lock(); bbr_audio_unlock(NULL);
	const SDL_AudioSpec spec = { SDL_AUDIO_F32, 2, 44100 };
	if (SDL_InitSubSystem(SDL_INIT_AUDIO))
		g_stream = SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &spec, pull, NULL);
	SDL_SetAtomicInt(&g_quit, 0);
	if (g_stream == NULL)
	{
		fprintf(stderr, "no sound device: %s\n", SDL_GetError());
		g_silent = SDL_CreateThread(silent, "no sound", NULL);
	}
	else
	{
		if (getenv("BBR_MUTE") != NULL) SDL_SetAudioStreamGain(g_stream, 0.0f);
		SDL_ResumeAudioStreamDevice(g_stream);
	}
	g_warm = SDL_CreateThread(warm, "sounds", NULL);   // without it each sound is decoded when first played
}

void audio_output_shutdown(void)
{
	SDL_SetAtomicInt(&g_quit, 1);
	if (g_warm != NULL) SDL_WaitThread(g_warm, NULL);   // gone before audio_shutdown frees what they read
	if (g_silent != NULL) SDL_WaitThread(g_silent, NULL);
	g_warm = g_silent = NULL;
	if (g_stream != NULL) SDL_DestroyAudioStream(g_stream);
	g_stream = NULL;
}
