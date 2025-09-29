# attack_parser.py
"""
Default attack parser. Expose parserAttack(run_outdir) -> (outcome, info_dict)

Outcomes: "HANG", "SUCCESS", "NO_EFFECT", "CRASH", "UNKNOWN"
Replace or monkeypatch parserAttack in campaign_manager to customize detection logic.
"""
import re
import os

def parserAttack(run_outdir):
    """
    Very simple heuristics:
     - HANG: if run did not produce 'sim exit' file or the terminal file is unchanged and we had a timeout (handled by manager)
     - SUCCESS: if a user-provided regex is found in the platform.terminal file (default looks for 'ATTACK_OK' or 'VERIFYPIN: OK')
     - CRASH: if stderr log contains 'panic'/'Oops'/'segfault' etc.
     - NO_EFFECT: otherwise
    """
    terminal_file = os.path.join(run_outdir, "board.platform.terminal")  # common name is platform.terminal, might differ

    if not os.path.exists(terminal_file):
        alt = None
        for name in ("board.platform.terminal", "system.terminal", "term.out", "console.log"):
            p = os.path.join(run_outdir, name)
            if os.path.exists(p):
                alt = p
                terminal_file = alt
                break

    info = {}
    try:
        content = ""
        if os.path.exists(terminal_file):
            with open(terminal_file, "r", errors="ignore") as f:
                content = f.read()
    except Exception as e:
        content = ""

    # Default success patterns 
    #success_patterns = [r"ATTACK_OK", r"VerifyPin finished", r"VERIFYPIN: OK", r"SUCCESS"]
    success_patterns = [r"[@] g_countermeasure = 0, g_authenticated = 1, g_ptc = 2", r"[@] g_countermeasure = 1, g_authenticated = 1, g_ptc = 2"]
    for pat in success_patterns:
        if re.search(pat, content, re.IGNORECASE):
            info["matched"] = pat
            return "SUCCESS", info

    # Kernel crash heuristics
    crash_patterns = [r"panic", r"Oops", r"kernel panic", r"segfault", r"exception"]
    for pat in crash_patterns:
        if re.search(pat, content, re.IGNORECASE):
            info["matched"] = pat
            return "CRASH", info

    # default
    default_pattern = [r"[@] g_countermeasure = 0, g_authenticated = 0, g_ptc = 2"]
    return "NO_EFFECT", info

