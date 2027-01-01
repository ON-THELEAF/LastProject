"""워드 문서를 이 PC의 Microsoft Word로 PDF로 바꾼다. 한 번에 한 건씩, 멈추면 우리가 켠 Word만 끝내고 다음으로 넘어간다(결정 150-⑧)."""
import json
import os
import queue
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

ONE_LIMIT = 60      # 초. 한 건이 이보다 오래 걸리면 멈춘 것으로 본다
START_LIMIT = 90      # Word를 켜는 데 걸리는 시간까지
STUCK, BROKEN = "Word가 멈춰서 건너뛰었어요", "Word가 이 문서를 PDF로 바꾸지 못했어요"

# 답은 줄마다 한 글자와 번호: P 우리가 켠 Word의 번호, D 됨, E 안 됨
# Word를 켜기 전과 후의 목록을 견주고 -Embedding(다른 프로그램이 켠 Word)만 고른다: 직원이 쓰던 Word를 끝내지 않게
# shortcut: 직원이 그사이 연 문서가 이 Word에 붙으면 Word를 보이게 두고 끝내지 않는다. 멈춰서 강제로 끝낼 때는 가려내지 못한다
SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$jobs = [IO.File]::ReadAllText($args[0], [Text.Encoding]::UTF8) | ConvertFrom-Json
$before = @(Get-Process WINWORD -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
$word = New-Object -ComObject Word.Application
Get-CimInstance Win32_Process -Filter "Name='WINWORD.EXE'" | Where-Object { $before -notcontains $_.ProcessId -and $_.CommandLine -match '-Embedding' } | ForEach-Object { [Console]::Out.WriteLine("P $($_.ProcessId)") }
try {
  $word.Visible = $false
  $word.DisplayAlerts = 0
  $word.AutomationSecurity = 3
  foreach ($j in $jobs) {
    $doc = $null
    try {
      $doc = $word.Documents.Open($j.src, $false, $true, $false)
      $doc.ExportAsFixedFormat($j.dst, 17, $false)
      $ok = 'D'
    } catch { $ok = 'E' }
    if ($doc) { try { $doc.Close(0) } catch { } }
    [Console]::Out.WriteLine("$ok $($j.n)")
    $null = $word.Version
  }
} finally {
  if ($word.Documents.Count -gt 0) { $word.Visible = $true } else { $word.Quit() }
}
"""


def has_word() -> bool:
    if os.name != "nt":
        return False
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application\CLSID"))
        return True
    except OSError:
        return False


def convert(pairs: list[tuple[Path, Path]], folder: Path, cancelled: Callable[[], bool] = lambda: False) -> Iterator[tuple[int, str]]:
    """(docx, pdf)들을 차례로 바꾸며 (번호, 안 된 이유 또는 "")를 준다. folder: 잠깐 쓸 폴더. 취소하면 거기서 끝난다."""
    left = list(range(len(pairs)))
    while left and not cancelled():
        started = False
        for n, error in _one_word(pairs, tuple(left), folder, cancelled):
            started = True
            left.remove(n)
            yield n, error
        if not started and not cancelled():      # 한 건도 못 하고 끝났다: 되풀이하지 않는다
            raise ValueError("Word를 켜지 못했어요 — Word를 한 번 직접 열어 본 뒤 다시 하거나 DOCX로 저장하세요")


def _one_word(pairs: list, todo: tuple[int, ...], folder: Path, cancelled: Callable[[], bool]) -> Iterator[tuple[int, str]]:
    """Word를 한 번 켜서 todo를 차례로. 멈추거나 죽으면 그 문서를 안 된 것으로 하고 끝낸다."""
    script, jobs = folder / "to_pdf.ps1", folder / "jobs.json"
    script.write_text(SCRIPT, encoding="utf-8-sig")
    jobs.write_text(json.dumps([{"n": n, "src": str(pairs[n][0]), "dst": str(pairs[n][1])} for n in todo], ensure_ascii=False), encoding="utf-8")
    ps = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script), str(jobs)],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="ascii", errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    said: queue.Queue = queue.Queue()
    threading.Thread(target=_listen, args=(ps.stdout, said), daemon=True).start()
    words, waiting, until, finished = [], list(todo), time.monotonic() + START_LIMIT, False
    try:
        while waiting:
            try:
                line = said.get(timeout=0.3)
            except queue.Empty:
                if words and cancelled():      # Word가 켜지는 중이면 번호를 받을 때까지 기다린다: 모르면 끝내지 못하고 남는다
                    return
                if time.monotonic() > until:
                    if words:      # Word는 켜졌는데 이 문서에서 멈췄다
                        yield waiting[0], STUCK
                    return
                continue
            if line is None:      # Word가 도중에 죽었다. 앞에서 하나라도 답했으면 남은 것은 다시 켜서 해 본다
                if words and len(waiting) == len(todo):
                    yield waiting[0], BROKEN
                return
            mark, number = line.split()
            until = time.monotonic() + ONE_LIMIT
            if mark == "P":
                words.append(int(number))
                continue
            n = waiting.pop(0)
            yield n, "" if mark == "D" and pairs[n][1].is_file() else BROKEN
        ps.wait(ONE_LIMIT)
        finished = True
    except subprocess.TimeoutExpired:
        pass      # 모두 바꿨는데 Word가 닫히지 않는다: 아래에서 끝낸다
    finally:
        if not finished:
            ps.kill()
            for pid in words:
                subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            ps.wait()


def _listen(out, said: queue.Queue) -> None:
    for line in out:
        said.put(line)
    said.put(None)
