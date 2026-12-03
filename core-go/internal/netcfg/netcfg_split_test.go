package netcfg

import (
	"net/netip"
	"strings"
	"testing"
)

func TestSplitPrefixes(t *testing.T) {
	cases := map[int]string{
		1: "0.0.0.0/1 128.0.0.0/1",
		2: "0.0.0.0/2 64.0.0.0/2 128.0.0.0/2 192.0.0.0/2",
		3: "0.0.0.0/3 32.0.0.0/3 64.0.0.0/3 96.0.0.0/3 128.0.0.0/3 160.0.0.0/3 192.0.0.0/3 224.0.0.0/3",
	}
	for bits, want := range cases {
		var got []string
		for _, p := range splitPrefixes(bits) {
			got = append(got, p.String())
		}
		if strings.Join(got, " ") != want {
			t.Errorf("/%d: got %q, want %q", bits, strings.Join(got, " "), want)
		}
	}
	defer func() {
		if recover() == nil {
			t.Error("length 0 must panic")
		}
	}()
	splitPrefixes(0)
}

func TestCoverIPv4(t *testing.T) {
	pfx := func(s string) netip.Prefix { return netip.MustParsePrefix(s) }
	set := func(ss ...string) map[netip.Prefix]bool {
		m := map[netip.Prefix]bool{}
		for _, s := range ss {
			m[pfx(s)] = true
		}
		return m
	}
	join := func(ps []netip.Prefix) string {
		var out []string
		for _, p := range ps {
			out = append(out, p.String())
		}
		return strings.Join(out, " ")
	}
	// nothing in the way: the /1 pair
	cover, unc := coverIPv4(func(netip.Prefix) bool { return false }, maxSplitBits, maxSplitRoutes)
	if join(cover) != "0.0.0.0/1 128.0.0.0/1" || len(unc) != 0 {
		t.Fatalf("free table: %q %q", join(cover), join(unc))
	}
	// a VPN with the /1 pair: the four /2
	taken := set("0.0.0.0/1", "128.0.0.0/1")
	cover, _ = coverIPv4(func(p netip.Prefix) bool { return taken[p] }, maxSplitBits, maxSplitRoutes)
	if join(cover) != "0.0.0.0/2 64.0.0.0/2 128.0.0.0/2 192.0.0.0/2" {
		t.Fatalf("/1 pair: %q", join(cover))
	}
	// a client holding /1, /2 and /3 everywhere (the China case): the sixteen /4
	taken = map[netip.Prefix]bool{}
	for bits := 1; bits <= 3; bits++ {
		for _, p := range splitPrefixes(bits) {
			taken[p] = true
		}
	}
	cover, unc = coverIPv4(func(p netip.Prefix) bool { return taken[p] }, maxSplitBits, maxSplitRoutes)
	if len(cover) != 16 || cover[0].Bits() != 4 || len(unc) != 0 {
		t.Fatalf("/1 to /3 taken: %d routes, first %s, uncovered %q", len(cover), cover[0], join(unc))
	}
	// a list of exact networks of mixed lengths: only the taken blocks are split; networks
	// inside a free block (0.0.0.0/5, 160.0.0.0/3) are the VPN's split routes, CoverVPNNets' job
	taken = set("0.0.0.0/1", "128.0.0.0/1", "0.0.0.0/2", "0.0.0.0/5", "160.0.0.0/3")
	cover, unc = coverIPv4(func(p netip.Prefix) bool { return taken[p] }, maxSplitBits, maxSplitRoutes)
	if join(cover) != "0.0.0.0/3 32.0.0.0/3 64.0.0.0/2 128.0.0.0/2 192.0.0.0/2" || len(unc) != 0 {
		t.Fatalf("mixed list: %q %q", join(cover), join(unc))
	}
	for _, p := range cover {
		if taken[p] {
			t.Fatalf("%s is taken", p)
		}
	}
	// a block taken down to the limit is left out, the rest is still covered
	cover, unc = coverIPv4(func(p netip.Prefix) bool { return p.Addr().As4()[0] == 0 }, 4, maxSplitRoutes)
	if join(unc) != "0.0.0.0/4" || join(cover) != "16.0.0.0/4 32.0.0.0/3 64.0.0.0/2 128.0.0.0/1" {
		t.Fatalf("limit: %q %q", join(cover), join(unc))
	}
	// the route budget stops the splitting
	cover, unc = coverIPv4(func(p netip.Prefix) bool { return p.Bits() < 8 }, 10, 64)
	if len(cover) > 64 || len(unc) == 0 {
		t.Fatalf("budget: %d covered, %d uncovered", len(cover), len(unc))
	}
}
