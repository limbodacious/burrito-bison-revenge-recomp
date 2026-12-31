"""Decode each sound once. The runtime decodes a sound again, on the game's own thread, every time it starts
(the longest: 87 s of stereo MP3, decoded twice over). Here the decoded samples are kept, as the decoder's own
16-bit numbers, shared by every channel that plays them, and a quiet thread (winport/win_audio.c) decodes them
ahead of first use. The mixer does the same /32768 the decoder did, so the samples coming out are bit for bit
the same. Nothing is thrown away before shutdown, so no channel can ever point at freed memory. All of the
game's sounds together: 31 MB (the longest alone used to take that much while it played).
apply(text) takes audio.c as patch_win.py leaves it (with the lock) and returns the new text.
apply_media(text) does the same for avm2_media.c (every SoundChannel gets its soundComplete)."""

CACHE = r"""// ---------------------------------------------------------------------------
// Decoded sounds, kept until shutdown (tools/patch_sound.py)
// ---------------------------------------------------------------------------
typedef struct BbrPcm
{
	struct BbrPcm* next;
	const u8* data;        // the game's own bytes (fixed for the whole run): with the fields below, the key
	size_t data_size;
	u8 format, rate, sample_size, stereo;
	s16* pcm;              // interleaved, never changed or freed while a channel can see it
	size_t samples;        // per channel
	int channels, sample_rate;
} BbrPcm;
static BbrPcm* g_bbr_pcm;   // only touched with the lock held

// decode_mp3 in one pass instead of two, staying in 16 bits.
static s16* decode_mp3_s16(const u8* data, size_t data_size,
	size_t* out_samples, int* out_channels, int* out_rate)
{
	mp3dec_t dec;
	mp3dec_init(&dec);
	mp3dec_frame_info_t info;
	short pcm_buf[MINIMP3_MAX_SAMPLES_PER_FRAME];
	s16* result = NULL;
	size_t total = 0, used = 0, room = 0, offset = 0;
	int channels = 0, mixed = 0;

	while (offset < data_size)
	{
		int samples = mp3dec_decode_frame(&dec, data + offset,
			(int)(data_size - offset), pcm_buf, &info);
		if (info.frame_bytes == 0) break;
		if (samples > 0)
		{
			if (channels == 0) channels = info.channels;
			else if (info.channels != channels) mixed = 1;
			size_t n = (size_t)samples * info.channels;
			if (used + n > room)
			{
				room = (used + n) * 2;
				s16* bigger = (s16*)realloc(result, room * sizeof(s16));
				if (!bigger) { free(result); return NULL; }
				result = bigger;
			}
			memcpy(result + used, pcm_buf, n * sizeof(s16));
			used += n;
			total += samples;
		}
		offset += info.frame_bytes;
	}
	if (total == 0) { free(result); return NULL; }

	if (mixed || channels != info.channels)
	{
		// mono and stereo frames in one sound: let the original sort it out, then go back to 16 bits (exact)
		free(result);
		float* f = decode_mp3(data, data_size, out_samples, out_channels, out_rate);
		if (!f) return NULL;
		size_t n = *out_samples * (size_t)*out_channels;
		result = (s16*)malloc(n * sizeof(s16));
		if (result)
			for (size_t i = 0; i < n; i++) result[i] = (s16)(f[i] * 32768.0f);
		free(f);
		return result;
	}

	s16* fit = (s16*)realloc(result, used * sizeof(s16));
	*out_samples = total;
	*out_channels = info.channels;
	*out_rate = info.hz;
	return fit ? fit : result;
}

// Touches nothing shared, so it can run without the lock. NULL: unsupported format or nothing decoded.
static BbrPcm* bbr_pcm_decode(const SoundAsset* asset)
{
	s16* pcm = NULL;
	size_t pcm_samples = 0;
	int channels = 1;
	int sample_rate = rate_code_to_hz(asset->rate);

	if (asset->format == SOUND_FORMAT_MP3)
	{
		// MP3 data in DefineSound has a 2-byte SeekSamples field before the MP3 frames
		if (asset->data_size < 2) return NULL;
		pcm = decode_mp3_s16(asset->data + 2, asset->data_size - 2, &pcm_samples, &channels, &sample_rate);
	}
	else if (asset->format == SOUND_FORMAT_UNCOMPRESSED_NE ||
			 asset->format == SOUND_FORMAT_UNCOMPRESSED_LE)
	{
		channels = asset->stereo ? 2 : 1;
		int wide = asset->sample_size == 1;   // 16-bit
		pcm_samples = asset->data_size / ((wide ? 2 : 1) * channels);
		size_t n = pcm_samples * channels;
		pcm = (s16*)malloc((n ? n : 1) * sizeof(s16));
		if (pcm && wide)
			memcpy(pcm, asset->data, n * sizeof(s16));
		else if (pcm)
			for (size_t i = 0; i < n; i++)
				pcm[i] = (s16)((asset->data[i] - 128) * 256);   // /32768 gives (byte - 128) / 128
	}

	if (!pcm) return NULL;
	BbrPcm* p = (BbrPcm*)malloc(sizeof(BbrPcm));
	if (!p) { free(pcm); return NULL; }
	*p = (BbrPcm){ NULL, asset->data, asset->data_size, asset->format, asset->rate, asset->sample_size,
		asset->stereo, pcm, pcm_samples, channels, sample_rate };
	return p;
}

static BbrPcm* bbr_pcm_find(const SoundAsset* asset)   // lock held
{
	for (BbrPcm* p = g_bbr_pcm; p; p = p->next)
		if (p->data == asset->data && p->data_size == asset->data_size && p->format == asset->format
			&& p->rate == asset->rate && p->sample_size == asset->sample_size && p->stereo == asset->stereo)
			return p;
	return NULL;
}

static void bbr_pcm_keep(BbrPcm* p)   // lock held
{
	p->next = g_bbr_pcm;
	g_bbr_pcm = p;
}

// Decode sound number i before the game asks for it (winport/win_audio.c). 0: there is no such sound yet.
int bbr_sound_warm(SWFAppContext* app_context, size_t i)
{
	SoundAsset asset;
	{
		BBR_AUDIO_LOCK;
		AudioContext* ctx = get_audio_ctx(app_context);
		if (!ctx || i >= ctx->asset_count) return 0;
		asset = ctx->assets[i];   // a copy: the list moves when it grows
		if (bbr_pcm_find(&asset)) return 1;
	}
	BbrPcm* p = bbr_pcm_decode(&asset);   // the slow part, with the mixer and the game free to run
	if (p)
	{
		BBR_AUDIO_LOCK;
		if (get_audio_ctx(app_context) && !bbr_pcm_find(&asset)) bbr_pcm_keep(p);
		else { free(p->pcm); free(p); }   // the game got there first
	}
	return 1;
}

"""

PUBLIC = "// ---------------------------------------------------------------------------\n// Public API\n"

# the decoding inside start_sound_core, from this line up to the next
FIRST, LAST = "\t// Decode\n\tfloat* pcm = NULL;\n", "\tif (!pcm) return -1;\n\n\tSoundChannel* channel = &ctx->channels[ch];\n"
LOOKUP = """	// Decoded once; every later start shares it
	BbrPcm* kept = bbr_pcm_find(asset);
	if (!kept)
	{
		kept = bbr_pcm_decode(asset);
		if (!kept) return -1;
		bbr_pcm_keep(kept);
	}
	float* pcm = (float*)kept->pcm;   // really 16-bit: audio_mix reads it as such
	size_t pcm_samples = kept->samples;
	int channels = kept->channels;
	int sample_rate = kept->sample_rate;

	SoundChannel* channel = &ctx->channels[ch];
"""

def once(text, old, new, file="audio.c"):
    n = text.count(old)
    assert n == 1, f"{file} (sound): expected 1 of {old[:60]!r}, found {n}"
    return text.replace(old, new)

def apply(t):
    assert t.count(FIRST) == 1 and t.count(LAST) == 1, "audio.c (sound): start_sound_core changed"
    a, b = t.index(FIRST), t.index(LAST)
    old = t[a:b]
    assert a < b and "decode_mp3(mp3_data" in old and "pcm[i] = (asset->data[i] - 128) / 128.0f;" in old
    t = t[:a] + LOOKUP + t[b + len(LAST):]
    t = once(t, PUBLIC, CACHE + PUBLIC)

    # a channel only borrows its samples now: stopping it frees nothing
    t = once(t, """				if (ctx->channels[i].pcm_data)
				{
					free(ctx->channels[i].pcm_data);
					ctx->channels[i].pcm_data = NULL;
				}
""", "				ctx->channels[i].pcm_data = NULL;\n")
    t = once(t, """			if (ctx->channels[i].pcm_data)
			{
				free(ctx->channels[i].pcm_data);
				ctx->channels[i].pcm_data = NULL;
			}
""", "			ctx->channels[i].pcm_data = NULL;\n")
    t = once(t, """	if (channel->pcm_data)
	{
		free(channel->pcm_data);
		channel->pcm_data = NULL;
	}
""", "	channel->pcm_data = NULL;\n")
    # the two places in the mixer where a sound runs out
    t = once(t, """						ch->active = 0;
						free(ch->pcm_data);
""", """						ch->active = 0;
""")
    t = once(t, """					ch->active = 0;
					free(ch->pcm_data);
""", """					ch->active = 0;
""")
    assert "pcm_data);" not in t, "audio.c (sound): a channel's samples are still freed somewhere"

    t = once(t, """			float in_l = ch->pcm_data[int_pos * ch->channels];
			float in_r = (ch->channels > 1)
				? ch->pcm_data[int_pos * ch->channels + 1] : in_l;
""", """			const s16* pcm16 = (const s16*)ch->pcm_data;
			float in_l = pcm16[int_pos * ch->channels] / 32768.0f;
			float in_r = (ch->channels > 1)
				? pcm16[int_pos * ch->channels + 1] / 32768.0f : in_l;
""")
    assert "ch->pcm_data[" not in t, "audio.c (sound): something else reads the samples"

    return once(t, "	free(ctx->assets);\n", """	while (g_bbr_pcm)   // every channel was stopped above
	{
		BbrPcm* p = g_bbr_pcm;
		g_bbr_pcm = p->next;
		free(p->pcm);
		free(p);
	}

	free(ctx->assets);
""")

# The mixer runs on the sound card's thread, so a sound can end between the last poll and the next play(), which
# then takes its slot and used to overwrite its SoundChannel in the list: no soundComplete, ever. The game takes
# a sound off its list (25 at most) only on that event, so the effects went silent for good once 25 were lost.
ENDED = r"""#ifndef NO_GRAPHICS
// This channel's sound ran out and its mixer slot is already someone else's: hand it to the simulated clocks,
// run out too, so that this tick's poll sends its soundComplete (tools/patch_sound.py).
static void bbr_channel_ended(Avm2Object* obj)
{
	Avm2SoundChannelExt* sc = (Avm2SoundChannelExt*) obj->native_ext;
	sc->mixer_live = 0;
	sc->sim_elapsed_ms = sc->sim_duration_ms = sc->sim_final_ms = sc->mixer_len_ms;
	sc->sim_live = 1;
	for (int i = 0; i < AVM2_MAX_SIM_CHANNELS; i++)
		if (g_sim_channels[i] == NULL) { g_sim_channels[i] = obj; break; }
}
#endif

"""

# music_volume and sound_volume (settings.ini), in percent. In the mixer, so the game's own fades and its mute stay as they are.
# music: music1, music2, music3, music4, "Bison 8-bit" and music32 of the sounds movie.
VOLUME = """// tools/patch_sound.py: music_volume and sound_volume
static float bbr_volume(const SoundAsset* asset)
{
	static float part[2] = { -1.0f, -1.0f };
	if (part[1] < 0.0f)
	{
		static const char* const names[2] = { "BBR_MUSIC_VOL", "BBR_SOUND_VOL" };
		for (int i = 0; i < 2; i++)
		{
			const char* e = getenv(names[i]);
			const int percent = e != NULL && *e != 0 ? atoi(e) : 100;
			part[i] = (float) (percent < 0 ? 0 : percent > 100 ? 100 : percent) / 100.0f;
		}
	}
	if (asset == NULL) return part[1];
	const int id = asset->sound_id;
	return part[id == 2040 || id == 2045 || id == 2043 || id == 2042 || id == 2044 || id == 2015 ? 0 : 1];
}

"""

def apply_volume(t):
    head = "void audio_start_sound(SWFAppContext* app_context, u16 sound_id,\n"
    t = once(t, head, VOLUME + head)
    gain = "\t\tfor (size_t f = 0; f < frames; f++)\n\t\t{\n\t\t\tsize_t int_pos = (size_t)ch->pcm_position;\n"
    t = once(t, gain, "\t\tconst float bbr_vol = bbr_volume(ch->asset) * ctx->master_volume;\n" + gain)
    for a in "l", "r":
        mix = f"(in_l * ch->gain_l2{a} + in_r * ch->gain_r2{a}) * ctx->master_volume;"
        t = once(t, mix, mix.replace("ctx->master_volume", "bbr_vol"))
    return t

def apply_media(t):
    def swap(old, new):
        return once(t, old, new, "avm2_media.c")
    # room in the simulated clocks for more sounds than the game keeps
    t = swap("#define AVM2_MAX_SIM_CHANNELS 16\n", "#define AVM2_MAX_SIM_CHANNELS 64\n")
    head = "static Avm2Value sound_play(Avm2Activation* act)\n{"
    t = swap(head, ENDED + head)
    t = swap("\t\t\tsc->mixer_live = 1;\n\t\t\tg_live_channels[mch] = ch;\n",
             "\t\t\tsc->mixer_live = 1;\n"
             "\t\t\tif (g_live_channels[mch] != NULL) bbr_channel_ended(g_live_channels[mch]);\n"
             "\t\t\tg_live_channels[mch] = ch;\n")
    # The arena crowd screaming until the launch ("crowdLoop", sound 2053 of the sounds movie) plays at half volume.
    # BBR_QUIET_CROWD=0 gives the game's own volume. Set on the channel, so the game's volume changes keep it.
    t = swap("\tdouble mixer_len_ms;   // the playing sound's length (mixer drain -> position)\n",
             "\tdouble mixer_len_ms;   // the playing sound's length (mixer drain -> position)\n\tuint8_t bbr_quiet;\n")
    t = swap("\tgains[4] = (float) sc->st_volume / 100.0f;\n",
             "\tgains[4] = (float) sc->st_volume / 100.0f * (sc->bbr_quiet ? 0.5f : 1.0f);\n")
    t = swap("\t\tfloat gains[5];\n\t\tsc_mixer_gains(sc, gains);\n\t\tuint32_t gen = 0;\n",
             "\t\tconst char* quiet = getenv(\"BBR_QUIET_CROWD\");\n"
             "\t\tsc->bbr_quiet = s->char_id == 2053 && (quiet == NULL || quiet[0] != '0');\n"
             "\t\tif (sc->bbr_quiet) fprintf(stderr, \"[audio] crowd at half volume\\n\");\n"
             "\t\tfloat gains[5];\n\t\tsc_mixer_gains(sc, gains);\n\t\tuint32_t gen = 0;\n")
    # A sound the mixer did not take (all 32 slots busy, or it could not be decoded) ends too, by the clock the
    # test build already uses for this. Flash returns null there, but this game then stops with an error.
    return swap("#ifdef SWF_HARNESS_WITH_AUDIO\n\t// test.toml",
                "#if defined(SWF_HARNESS_WITH_AUDIO) || !defined(NO_GRAPHICS)\n\t// test.toml")
