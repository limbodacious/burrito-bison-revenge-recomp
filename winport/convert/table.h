// A big table of numbers, kept as numbers. The converter writes its tables as C text through "<<"; this takes the same
// "<<" calls and stores the 32-bit values a C compiler would have read from that text. Anything unexpected stops it.
#pragma once
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iomanip>
#include <ios>
#include <ostream>
#include <string>
#include <type_traits>
#include <utility>
#include <vector>

class Table
{
	std::vector<uint32_t> words;
	std::ostream form{nullptr};   // remembers fixed and setprecision
	char part[64]; int parts = 0;   // a number spelled out in text, so far
	bool done = false;              // the last value came as a number: only its f or u may follow
	const bool floats;

	[[noreturn]] void bad(const char* why) { fprintf(stderr, "table: %s\n", why); fflush(stderr); _Exit(4); }
	void add(float f) { uint32_t w; memcpy(&w, &f, 4); words.push_back(w); }

	void finish()
	{
		if (!parts) return;
		part[parts] = 0;
		char* end;
		if (floats)
		{
			float f = strtof(part, &end);
			if (*end == 'f') end++;
			add(f);
		}
		else
		{
			unsigned long long v = strtoull(part, &end, 0);
			if (*end == 'u') end++;
			if (v > 0xFFFFFFFFull || part[0] == '-') bad("number too big");
			words.push_back((uint32_t) v);
		}
		if (end != part + parts) bad(part);
		parts = 0;
	}

	void letter(char c)
	{
		if (c == ',' || c == ' ' || c == '\t' || c == '\n' || c == '{' || c == '}') { finish(); done = false; return; }
		if (done) { if (c == (floats ? 'f' : 'u')) return; bad("text right after a number"); }
		if (!isalnum((unsigned char) c) && c != '.' && c != '-' && c != '+') bad("not a number");
		if (parts == (int) sizeof part - 1) bad("number too long");
		part[parts++] = c;
	}

	void before()   // a value arrives as a number: only "0x" may stand in front of it
	{
		if (done || (parts && !(parts == 2 && part[0] == '0' && part[1] == 'x'))) bad("two numbers run together");
		parts = 0; done = true;
	}

public:
	explicit Table(bool is_floats) : floats(is_floats) {}
	size_t size() const { return words.size(); }
	uint32_t& operator[](size_t i) { return words[i]; }

	Table& operator<<(const char* s) { while (*s) letter(*s++); return *this; }
	Table& operator<<(const std::string& s) { for (char c : s) letter(c); return *this; }
	Table& operator<<(std::ostream& (*)(std::ostream&)) { letter('\n'); return *this; }   // endl
	Table& operator<<(std::ios_base& (*how)(std::ios_base&)) { how(form); return *this; }
	Table& operator<<(decltype(std::setprecision(0)) how) { form << how; return *this; }

	template <class T, class = std::enable_if_t<std::is_arithmetic_v<T>>> Table& operator<<(T v)
	{
		static_assert(sizeof(T) > 1, "a letter or a byte");
		before();
		if constexpr (std::is_floating_point_v<T>)
		{
			if (!floats) bad("a fraction in a whole-number table");
			const bool fixed = (form.flags() & std::ios_base::floatfield) == std::ios_base::fixed;
			double d = v;
			if (fixed && form.precision() == 1 && std::is_same_v<T, float> && std::fabs(d) < 1e8)
			{
				// what "%.1f" prints, read back: ten times a float is exact in a double
				double r = std::nearbyint(d * 10.0) / 10.0;
				add((float) r); 
				return *this;
			}
			if (!std::isfinite(d)) bad("not finite");
			char text[400]; snprintf(text, sizeof text, fixed ? "%.*f" : "%.*g", (int) form.precision(), d);
			add(strtof(text, nullptr));
		}
		else
		{
			if (v < 0 || (unsigned long long) v > 0xFFFFFFFFull) bad("whole number out of range");
			if (floats) bad("a whole number in a fraction table"); 
			words.push_back((uint32_t) v);
		}
		return *this;
	}

	std::vector<uint32_t> take() { finish(); return std::move(words); }
};
