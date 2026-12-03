package netcfg

import (
	"fmt"
	"net/netip"
)

// splitPrefixes lists the IPv4 prefixes of the given length that together cover
// the whole address space: /1 gives 0.0.0.0/1 and 128.0.0.0/1, /2 four blocks and
// so on. Longer prefixes win the route lookup, which lets the tunnel take over
// from a VPN that already holds the /1 pair.
func splitPrefixes(bits int) []netip.Prefix {
	if bits < 1 || bits > 8 {
		panic(fmt.Sprintf("splitPrefixes: unsupported length %d", bits))
	}
	n := 1 << bits
	out := make([]netip.Prefix, 0, n)
	for i := 0; i < n; i++ {
		first := byte(i << (8 - bits))
		out = append(out, netip.PrefixFrom(netip.AddrFrom4([4]byte{first, 0, 0, 0}), bits))
	}
	return out
}

// halves splits a prefix into its two longer halves (nil for a /32).
func halves(p netip.Prefix) []netip.Prefix {
	if p.Bits() >= 32 {
		return nil
	}
	lo := netip.PrefixFrom(p.Masked().Addr(), p.Bits()+1)
	a := p.Masked().Addr().As4()
	bit := 31 - p.Bits()
	v := uint32(a[0])<<24 | uint32(a[1])<<16 | uint32(a[2])<<8 | uint32(a[3])
	v |= 1 << bit
	hi := netip.PrefixFrom(netip.AddrFrom4([4]byte{byte(v >> 24), byte(v >> 16), byte(v >> 8), byte(v)}), p.Bits()+1)
	return []netip.Prefix{lo, hi}
}

// maxSplitBits is the longest prefix the tunnel routes may get and maxSplitRoutes how many
// of them there may be. A VPN usually holds the /1 pair, so ours are the four /2; a VPN that
// itself fell back to /2 pushes ours to /3. Some clients (seen in China with 3.6.17) hold a
// long list of exact networks of many lengths, so each taken block is split on its own
// instead of moving the whole table one level down.
const (
	maxSplitBits   = 10
	maxSplitRoutes = 1024
)

// coverIPv4 returns prefixes that together cover the IPv4 space and that are not taken:
// a taken prefix is replaced by its two halves, again and again, up to maxBits and maxRoutes.
// Blocks that stay taken down to the limits come back in uncovered (they are left to whoever
// holds them). The cover is sorted by address.
func coverIPv4(taken func(netip.Prefix) bool, maxBits, maxRoutes int) (cover, uncovered []netip.Prefix) {
	queue := splitPrefixes(1)
	for len(queue) > 0 {
		p := queue[0]
		queue = queue[1:]
		if !taken(p) {
			cover = append(cover, p)
			continue
		}
		if p.Bits() >= maxBits || len(cover)+len(queue)+2 > maxRoutes {
			uncovered = append(uncovered, p)
			continue
		}
		queue = append(queue, halves(p)...)
	}
	sortPrefixes(cover)
	sortPrefixes(uncovered)
	return cover, uncovered
}

func sortPrefixes(ps []netip.Prefix) {
	for i := 1; i < len(ps); i++ {
		for j := i; j > 0 && ps[j].Addr().Less(ps[j-1].Addr()); j-- {
			ps[j], ps[j-1] = ps[j-1], ps[j]
		}
	}
}

// lastSplitBits remembers the longest prefix the last addSplitRoutes installed.
var lastSplitBits int

// SplitBits reports the longest prefix length of the tunnel routes installed last (0 before any).
func SplitBits() int { return lastSplitBits }
