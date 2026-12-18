"""Patch the local bot without replacing unrelated server changes."""
from pathlib import Path
import sys

def patch(text):
    if 'def happ_subscription(' in text:
        return text
    def insert(old, new):
        nonlocal text
        if text.count(old) != 1:
            raise ValueError('Версия бота отличается, установка остановлена: '+old[:35])
        text = text.replace(old, new)
    insert('def vpn_link(uid_str):', '''def happ_subscription(u):
    import hashlib, ipaddress, uuid
    if not active(u) or not u["uuid"] or not os.path.isfile(os.path.join(DIR, "happ.enabled")):
        return ""
    try:
        if uuid.UUID(u["uuid"]).version != 4:
            return ""
        ip = ipaddress.IPv4Address(read(os.path.join(DIR, "ip")))
    except ValueError:
        return ""
    token = hashlib.sha256(("evermore-happ-v1:" + u["uuid"]).encode()).hexdigest()
    return f"https://{ip}:9443/sub/{token}"


def vpn_link(uid_str):''')
    insert('"l": vpn_link(u["uuid"]) if u["uuid"] else "",', '''"l": vpn_link(u["uuid"]) if u["uuid"] else "",
        "sub": happ_subscription(u),''')
    insert('cmd not in ("/start", "/key",', 'cmd not in ("/start", "/happ", "/key",')
    insert('    if cmd == "/key":', '''    if cmd == "/happ":
        link = happ_subscription(u)
        if not link:
            send(chat, "Подписка HAPP пока недоступна. Обратитесь в поддержку.")
            return
        send(chat, "🔐 <b>Подписка HAPP для телефона и ПК</b>\\n\\n"
             f"<code>{esc(link)}</code>\\n\\n"
             "Скопируйте только адрес https:// и добавьте в HAPP через «+» → «Из буфера обмена». "
             "Выберите Evermore VPN. Не передавайте ссылку другим людям.")
        return
    if cmd == "/key":''')
    insert('{"command": "key", "description": "Мой ключ"},', '''{"command": "key", "description": "Мой ключ"},
        *([{"command": "happ", "description": "Подписка HAPP для телефона и ПК"}]
          if os.path.isfile(os.path.join(DIR, "happ.enabled")) else []),''')
    compile(text, 'bot.py', 'exec')
    return text

if __name__ == '__main__':
    Path(sys.argv[2]).write_text(patch(Path(sys.argv[1]).read_text()))
