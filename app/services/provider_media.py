"""Bounded provider-result HTTPS download. Never use for user-supplied URLs."""
import http.client
import ipaddress
import re
import socket
import ssl
import time
from urllib.parse import urlsplit, urljoin


def public_ip(value):
    try:
        ip=ipaddress.ip_address(value)
        if isinstance(ip,ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip=ip.ipv4_mapped
        return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local)
    except ValueError:
        return False


def target(url):
    if not isinstance(url,str) or len(url)>8192 or any(ord(c)<33 or ord(c)>126 for c in url):
        raise ValueError("Некорректный адрес видео провайдера")
    p=urlsplit(url)
    host=p.hostname or ""
    if p.scheme!="https" or p.username or p.password or p.port not in (443,None) or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?",host) or "." not in host:
        raise ValueError("Некорректный HTTPS адрес провайдера")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("IP-адрес вместо домена не разрешён")
    return host,(p.path or "/")+("?" + p.query if p.query else "")


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self,host,ip,timeout=25):
        super().__init__(host,443,timeout=timeout,context=ssl.create_default_context())
        self.ip=ip
    def connect(self):
        raw=socket.create_connection((self.ip,443),self.timeout)
        try:
            self.sock=self._context.wrap_socket(raw,server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def download_provider_video(url,destination,max_bytes=50_000_000,allowed_hosts=None,*,accept="video/mp4,video/*,application/octet-stream"):
    """Pin each connection to an already checked public IP; verify TLS hostname.
    No credentials, environment proxies, private IPs or unchecked redirects.
    """
    deadline=time.monotonic()+120
    for _ in range(3):
        host,path=target(url)
        if allowed_hosts is not None and host not in allowed_hosts:
            raise ValueError("Домен результата требует проверки")
        addresses=list(dict.fromkeys(x[4][0] for x in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)))
        if not addresses or any(not public_ip(ip) for ip in addresses):
            raise ValueError("Непубличный адрес результата заблокирован")
        connection=PinnedHTTPS(host,addresses[0])
        try:
            connection.request("GET",path,headers={"Accept":accept,"Accept-Encoding":"identity","User-Agent":"NEYRONIX-Media/1.0"})
            response=connection.getresponse()
            if response.status in (301,302,303,307,308):
                location=response.getheader("Location")
                if not location:
                    raise ValueError("Нет адреса перенаправления")
                url=urljoin(url,location)
                continue
            if response.status!=200:
                raise OSError("Видео провайдера временно недоступно")
            length=response.getheader("Content-Length")
            if length and (not length.isdigit() or int(length)>max_bytes):
                raise ValueError("Видео превышает лимит размера")
            total=0
            with open(destination,"wb") as file:
                while True:
                    if time.monotonic()>deadline:
                        raise TimeoutError("Превышено время скачивания")
                    chunk=response.read(65536)
                    if not chunk:
                        break
                    total+=len(chunk)
                    if total>max_bytes:
                        raise ValueError("Видео превышает лимит размера")
                    file.write(chunk)
            if total<512 or (length and total!=int(length)):
                raise OSError("Неполный MP4")
            return total
        finally:
            connection.close()
    raise ValueError("Слишком много перенаправлений")


def security_smoke():
    bad=["http://example.com/a","https://127.0.0.1/a","https://user@example.com/a","https://example.com:444/a","https://localhost/a"]
    rejected=True
    for value in bad:
        try: target(value)
        except ValueError: continue
        rejected=False
    return {"private_network_blocked":all(not public_ip(x) for x in ("127.0.0.1","10.0.0.1","169.254.169.254","::1","fc00::1","::ffff:192.168.1.1","224.0.0.1")),
            "unsafe_urls_blocked":rejected,"public_https":public_ip("8.8.8.8") and target("https://example.com/a?b=c")==("example.com","/a?b=c")}
