"""Защита почты на GitHub: отказ GH007 и скрытая почта (noreply) для фиксаций, которые ещё не отправлены.

GitHub не принимает фиксации с настоящей почтой автора, если в настройках включены «Keep my email addresses private»
и «Block command line pushes that expose my email». Замена почты переписывает только неотправленные фиксации (их нет
ни на одном сервере) и только по согласию человека. Файлы и их содержимое не меняются: у новой фиксации то же дерево,
тот же текст и те же даты.
"""

from __future__ import annotations

from mkga.vcs import undone
from mkga.vcs.git import VcsError

_FIELDS = "%T%x00%P%x00%an%x00%ae%x00%aI%x00%cn%x00%ce%x00%cI%x00%B"


def refused(lines) -> bool:
    """Отказ GitHub из-за защиты почты (по ответу git)."""
    low = "\n".join(lines).lower()
    return "gh007" in low or "email privacy restrictions" in low


def address(provider, login: str) -> str:
    """Скрытая почта вошедшего пользователя: `<номер>+<имя>@users.noreply.github.com`."""
    try:
        data = provider._api("GET", "/user")
        return f"{int(data['id'])}+{data['login']}@users.noreply.github.com"
    except Exception:          # нет связи или номера: короткая форма тоже скрытая, отправку она не блокирует
        return f"{login}@users.noreply.github.com"


def _text(repo, *args) -> str:
    return repo._run(*args, read_only=True).decode("utf-8", "replace")


def unsent(repo) -> list[str]:
    """Фиксации текущей ветки, которых нет на сервере, от старых к новым."""
    return _text(repo, "rev-list", "--reverse", "--topo-order", "HEAD", "--not", "--remotes=origin").split()


def current_email(repo) -> str:
    try:
        return _text(repo, "config", "user.email").strip()
    except VcsError:
        return ""


def replace(repo, email: str) -> int:
    """Заменить свою почту в неотправленных фиксациях на `email` и запомнить её для этого проекта.

    Чужая почта (другого автора) остаётся как есть. Возвращает число переписанных фиксаций.
    """
    mine = current_email(repo).lower()
    head = repo._head()
    mapping: dict[str, str] = {}
    changed = 0
    for old in unsent(repo):
        tree, parents, an, ae, ad, cn, ce, cd, message = _text(repo, "log", "-1", f"--format={_FIELDS}",
                                                               old).split("\0", 8)
        own = {ae.lower() == mine, ce.lower() == mine}
        if True not in own and not any(p in mapping for p in parents.split()):
            continue
        env = {"GIT_AUTHOR_NAME": an, "GIT_AUTHOR_EMAIL": email if ae.lower() == mine else ae,
               "GIT_AUTHOR_DATE": ad, "GIT_COMMITTER_NAME": cn,
               "GIT_COMMITTER_EMAIL": email if ce.lower() == mine else ce, "GIT_COMMITTER_DATE": cd}
        args = ["commit-tree", tree]
        for parent in parents.split():
            args += ["-p", mapping.get(parent, parent)]
        message = message[:-1] if message.endswith("\n") else message      # перевод строки добавил `git log`
        mapping[old] = repo._run(*args, "-F", "-", input=message, env=env).decode("ascii").strip()
        changed += 1
    if not mapping:
        raise VcsError("В неотправленных фиксациях нет вашей почты: заменить нечего. Откройте на GitHub "
                       "Settings → Emails и снимите галочку «Block command line pushes that expose my email».")
    repo._run("update-ref", "-m", "MKGA: скрытая почта GitHub", "HEAD", mapping.get(head, head), head)
    repo._run("config", "user.email", email)
    _follow(repo, mapping)
    return changed


def _follow(repo, mapping: dict[str, str]) -> None:
    """Записи об отменяемых получениях и слияниях должны указывать на новые номера фиксаций."""
    path = undone._journal(repo)
    if not path.is_file():
        return
    records = undone._load(path)
    for record in records:
        for key in ("old", "new", "merge_head"):
            if record.get(key) in mapping:
                record[key] = mapping[record[key]]
    undone._save(path, records)
