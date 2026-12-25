import socket,threading,base64
OK=base64.b64encode(b"user:pass").decode()
def pipe(a,b):
    try:
        while (d:=a.recv(65536)): b.sendall(d)
    except OSError: pass
    try: b.shutdown(socket.SHUT_WR)
    except OSError: pass
def h(c):
    try:
        c.settimeout(20); b=b""
        while b"\r\n\r\n" not in b:
            d=c.recv(4096)
            if not d: return c.close()
            b+=d
            if b[0]==5: return c.close()
        head,rest=b.split(b"\r\n\r\n",1); lines=head.decode("latin1").split("\r\n"); m,u,_=lines[0].split()
        if OK not in head.decode("latin1"): c.sendall(b"HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic\r\nContent-Length: 0\r\n\r\n"); return c.close()
        if m=="CONNECT": host,port=u.rsplit(":",1)
        else:
            hp,_,path=u[7:].partition("/"); host,_,port=hp.partition(":"); port=port or 80
        r=socket.create_connection((host,int(port)),10)
        if m=="CONNECT": c.sendall(b"HTTP/1.1 200 OK\r\n\r\n"); r.sendall(rest)
        else: r.sendall((f"{m} /{path} HTTP/1.1\r\n"+"\r\n".join(l for l in lines[1:] if not l.lower().startswith("proxy-"))+"\r\n\r\n").encode("latin1")+rest)
        c.settimeout(None); r.settimeout(None)
        threading.Thread(target=pipe,args=(c,r),daemon=True).start(); pipe(r,c)
    except Exception: c.close()
s=socket.socket(); s.bind(("127.0.0.1",18899)); s.listen(50)
while 1: threading.Thread(target=h,args=(s.accept()[0],),daemon=True).start()
