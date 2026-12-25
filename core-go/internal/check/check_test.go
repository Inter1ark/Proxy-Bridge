package check

import (
	"net"
	"strings"
	"testing"
)

func TestClassify(t *testing.T) {
	get := `Get "http://ip-api.com/json/": `
	for text, want := range map[string]string{
		get + "http connect: proxy answered 401 Unauthorized":                  CodeAuth,
		get + "http connect: proxy answered 407 Proxy Authentication Required": CodeAuth,
		get + "socks5: authentication failed":                                  CodeAuth,
		"timeout":                                                              CodeTimeout,
		get + "connect to proxy 1.2.3.4:80: dial tcp 1.2.3.4:80: connect: connection refused":     CodeRefused,
		get + "connect to proxy 1.2.3.4:80: dial tcp 1.2.3.4:80: connect: network is unreachable": CodeOffline,
		get + "http connect reply: EOF": CodeReset,
		get + "socks5 greeting reply: read tcp 1.1.1.1:5->2.2.2.2:6: connection reset by peer": CodeReset,
		get + "http connect: proxy answered 503 Service Unavailable":                           CodeBad,
		"cannot resolve proxy.example":                                                         CodeDNS,
	} {
		if got := Classify(text); got != want {
			t.Errorf("%q: got %s, want %s", text, got, want)
		}
	}
}

// fake starts a proxy that sends one fixed answer to whatever it gets and closes.
func fake(t *testing.T, answer string) string {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { ln.Close() })
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			go func() {
				buf := make([]byte, 1024)
				c.Read(buf)
				c.Write([]byte(answer))
				c.Close()
			}()
		}
	}()
	return ln.Addr().String()
}

func TestProxyCodes(t *testing.T) {
	denied := fake(t, "HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n")
	if r := Proxy("http://u:p@"+denied, "ru"); r.OK || r.Code != CodeAuth {
		t.Errorf("wrong password: %+v", r)
	}
	silent := fake(t, "")
	if r := Proxy("socks5://u:p@"+silent, "ru"); r.OK || r.Code != CodeReset {
		t.Errorf("closed connection: %+v", r)
	}
	ln, _ := net.Listen("tcp", "127.0.0.1:0")
	addr := ln.Addr().String()
	ln.Close()
	if r := Proxy("http://"+addr, "ru"); r.OK || r.Code != CodeRefused {
		t.Errorf("closed port: %+v", r)
	}
	if !strings.Contains(JSON("http://"+addr, "ru"), `"code":"refused"`) {
		t.Error("the code is missing in the JSON")
	}
}
