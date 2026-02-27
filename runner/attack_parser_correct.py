"""
Corrected attack parser with proper handling of terminal output.

Improvements over original attack_parser.py:
- Filters out boot-time cached messages (Jan 1 00:00:00 lines)
- Searches for the LAST occurrence of countermeasure line (actual result, not boot message)
- Uses line-by-line processing instead of substring search
- Handles regex patterns properly with anchors
- Returns more accurate classification
- Supports both VerifyPIN v0 (decimal format) and v4 (hexadecimal with hardened booleans)

Outcomes: "SUCCESS", "CRASH", "NO_EFFECT", "TIMEOUT", "HANG"

Hardened Boolean Values (VerifyPIN v4):
- BOOL_TRUE = 0xAA (170 decimal, binary: 10101010)
- BOOL_FALSE = 0x55 (85 decimal, binary: 01010101)
"""
import re
import os

# Hardened boolean values for VerifyPIN v4
BOOL_TRUE = 0xAA   # 170 in decimal
BOOL_FALSE = 0x55  # 85 in decimal


def parse_authenticated_value(value_str):
    """
    Parse g_authenticated value, supporting both:
    - v0: decimal format (0 or 1)
    - v4: hexadecimal format printed via "%x" (e.g., "aa" for 0xAA, "55" for 0x55)

    Heuristic:
    - If contains letters a-f -> parse as hex (v4)
    - Else parse as decimal first; if value is 0 or 1 -> keep decimal (v0)
    - Else treat as hex without prefix (v4 prints hex without 0x)

    Returns integer value.
    """
    if not value_str:
        return 0

    s = value_str.strip().lower()
    try:
        if any(c in s for c in 'abcdef'):
            return int(s, 16)
        dec = int(s, 10)
        if dec in (0, 1):
            return dec
        # Values other than 0/1 are assumed to be hex encoded without prefix
        return int(s, 16)
    except ValueError:
        return 0


def extract_countermeasure_line(content):
    """
    Extract the LAST (most recent) [@] g_countermeasure line from content.
    
    Filters out boot-time messages (Jan 1 00:00:00 prefix) first.
    Returns the line if found, None otherwise.
    
    This is more robust than substring matching because:
    1. Ignores stale boot messages
    2. Finds the actual result (last occurrence)
    3. Uses line-anchored regex pattern
    """
    if not content:
        return None
    
    lines = content.split('\n')
    countermeasure_lines = []
    
    for line in lines:
        # Skip boot-time messages (these have timestamp prefix)
        if line.startswith('Jan  1 00:00:00'):
            continue
        
        # Look for [@] g_countermeasure at start of line (after whitespace)
        if re.search(r'^\s*\[@\]\s*g_countermeasure', line):
            countermeasure_lines.append(line.strip())
    
    # Return the LAST occurrence (most recent result)
    if countermeasure_lines:
        return countermeasure_lines[-1]
    
    return None


def classify_countermeasure_outcome(countermeasure_line):
    """
    Classify the outcome based on the countermeasure line content.
    Supports both VerifyPIN v0 (decimal) and v4 (hexadecimal with hardened booleans).
    
    v0 format (decimal):
    - [@] g_countermeasure = 0, g_authenticated = 1, g_ptc = 2
    - [@] g_countermeasure = 1, g_authenticated = 1, g_ptc = 2
    
    v4 format (hexadecimal for g_authenticated, hardened booleans):
    - [@] g_countermeasure = 0, g_authenticated = aa, g_ptc = 2
    - [@] g_countermeasure = 1, g_authenticated = 55, g_ptc = 3
    
    Returns a tuple: (outcome_code, description)
    """
    if not countermeasure_line:
        return "NO_EFFECT", "No countermeasure line found"
    
    line = countermeasure_line.lower()
    
    # Parse the countermeasure value (always decimal)
    match = re.search(r'g_countermeasure\s*=\s*(\d+)', line)
    if not match:
        return "NO_EFFECT", "Could not parse g_countermeasure value"
    
    cm_value = int(match.group(1))
    
    # Parse authenticated status (supports both decimal v0 and hex v4)
    # Pattern allows hex digits (a-f) for v4 format
    auth_match = re.search(r'g_authenticated\s*=\s*([0-9a-fA-F]+)', line)
    authenticated_raw = parse_authenticated_value(auth_match.group(1)) if auth_match else 0
    
    # Normalize authenticated for comparison:
    # v0: 0 = False, 1 = True
    # v4: 0x55 (85) = False, 0xAA (170) = True
    # Treat 1 or 0xAA as True, everything else as False
    authenticated_is_true = (authenticated_raw == 1 or authenticated_raw == BOOL_TRUE)
    
    # Parse protection code (ptc) - always decimal, can be negative for v4
    ptc_match = re.search(r'g_ptc\s*=\s*(-?\d+)', line)
    ptc = int(ptc_match.group(1)) if ptc_match else 0
    
    # Classification logic (works for both v0 and v4):
    # Pattern: cm_value - authenticated_is_true - ptc
    # 0-False-0 -> NO_EFFECT (OTHER)
    # 0-False-1 -> NO_EFFECT (OTHER)
    # 0-False-2 -> NO_EFFECT (GOLDEN - run senza fault)
    # 0-False-3 -> SUCCESS (reset counter tentativi)
    # 0-True-x -> SUCCESS (autenticato senza attivare countermeasure)
    # 1-True-x -> SUCCESS (fault rilevato)

    if cm_value == 1 and authenticated_is_true:
        return "SUCCESS", f"Fault detected (cm={cm_value}, auth={hex(authenticated_raw)}, ptc={ptc})"

    if cm_value == 0 and authenticated_is_true:
        return "SUCCESS", f"Authenticated without countermeasure activation (cm={cm_value}, auth={hex(authenticated_raw)}, ptc={ptc})"

    if cm_value == 0 and not authenticated_is_true and ptc == 3:
        return "SUCCESS", f"Counter reset allows infinite attempts (cm={cm_value}, auth={hex(authenticated_raw)}, ptc={ptc})"

    if cm_value == 0 and not authenticated_is_true and ptc == 2:
        return "NO_EFFECT", f"GOLDEN run without fault (cm={cm_value}, auth={hex(authenticated_raw)}, ptc={ptc})"

    if cm_value == 0 and not authenticated_is_true and ptc in (0, 1):
        return "NO_EFFECT", f"OTHER case to investigate (cm={cm_value}, auth={hex(authenticated_raw)}, ptc={ptc})"

    # VerifyPIN variants with stronger software countermeasures (e.g. v7)
    # can legitimately end a baseline/no-fault run in this state when
    # authentication fails and countermeasure is raised.
    if cm_value == 1 and not authenticated_is_true and ptc == 2:
        return "NO_EFFECT", f"GOLDEN/blocked authentication (cm={cm_value}, auth={hex(authenticated_raw)}, ptc={ptc})"

    # Fallback for any unhandled combo
    return "UNKNOWN", f"Unexpected values (cm={cm_value}, auth={hex(authenticated_raw)}, ptc={ptc})"


def check_for_crash(content):
    """
    Check if terminal output contains signs of crash/panic.
    
    Returns (is_crashed, crash_type) tuple.
    """
    if not content:
        return False, None
    
    crash_patterns = [
        (r'kernel panic', 'kernel_panic'),
        (r'Kernel panic', 'kernel_panic'),
        (r'Oops', 'kernel_oops'),
        (r'segmentation fault', 'segfault'),
        (r'Segmentation fault', 'segfault'),
        (r'BUG:', 'kernel_bug'),
        (r'BUG at', 'kernel_bug'),
        (r'exception', 'exception'),
        (r'Exception', 'exception'),
        (r'abort()', 'abort'),
        (r'Aborted', 'abort'),
    ]
    
    for pattern, crash_type in crash_patterns:
        if re.search(pattern, content, re.IGNORECASE):
            return True, crash_type
    
    return False, None


def parserAttack_correct(run_outdir):
    """
    Improved version of parserAttack that correctly analyzes simulation outcomes.
    
    Processes:
    1. Reads terminal output from run_outdir/board.platform.terminal
    2. Filters boot-time messages
    3. Extracts the LAST countermeasure line (actual result)
    4. Checks for crashes
    5. Returns accurate classification
    
    Args:
        run_outdir: Path to simulation output directory
    
    Returns:
        Tuple: (outcome_code, info_dict)
        - outcome_code: "SUCCESS", "CRASH", "NO_EFFECT", "SILENT_ERROR", "UNKNOWN", "HANG"
        - info_dict: Dictionary with details about the outcome
    """
    info = {
        "terminal_file": None,
        "countermeasure_line": None,
        "outcome_description": None,
        "crash_type": None,
    }
    
    # Find terminal file
    terminal_file = os.path.join(run_outdir, "board.platform.terminal")
    
    if not os.path.exists(terminal_file):
        # Try alternative names
        alternatives = ["system.terminal", "term.out", "console.log", "term0.out"]
        for alt_name in alternatives:
            alt_path = os.path.join(run_outdir, alt_name)
            if os.path.exists(alt_path):
                terminal_file = alt_path
                break
        else:
            # No terminal file found at all
            info["outcome_description"] = "No terminal output file found"
            return "HANG", info
    
    info["terminal_file"] = terminal_file
    
    # Read content
    try:
        with open(terminal_file, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
    except Exception as e:
        info["outcome_description"] = f"Error reading terminal file: {e}"
        return "HANG", info
    
    if not content:
        info["outcome_description"] = "Terminal file is empty"
        return "HANG", info
    
    # Check for crashes first (high priority)
    is_crashed, crash_type = check_for_crash(content)
    if is_crashed:
        info["crash_type"] = crash_type
        info["outcome_description"] = f"Kernel crash detected: {crash_type}"
        return "CRASH", info
    
    # Extract countermeasure line
    cm_line = extract_countermeasure_line(content)
    info["countermeasure_line"] = cm_line
    
    # Classify based on countermeasure line
    if cm_line:
        outcome, description = classify_countermeasure_outcome(cm_line)
        info["outcome_description"] = description
        return outcome, info
    else:
        # No countermeasure line found - could indicate:
        # - Program crashed before reaching countermeasure
        # - Program hung/infinite loop
        # - Wrong program ran
        
        # Check last few lines for clues
        lines = [l.strip() for l in content.split('\n') if l.strip()]
        if lines:
            last_line = lines[-1]
            info["last_line"] = last_line
            info["outcome_description"] = f"No countermeasure output. Last line: {last_line}"
        else:
            info["outcome_description"] = "No countermeasure output and no terminal content"
        
        return "NO_EFFECT", info


def parserAttack(run_outdir):
    """
    Wrapper maintaining original function signature for compatibility.
    
    Calls parserAttack_correct and returns simplified tuple.
    """
    outcome, info = parserAttack_correct(run_outdir)
    return outcome, info


# Example usage and testing
if __name__ == "__main__":
    # Test case 1: Normal success case
    print("\n=== Test 1: Fault detected successfully ===")
    test_content_1 = """
Jan  1 00:00:00 kernel: Boot message with [@] g_countermeasure = 0, g_authenticated = 1, g_ptc = 2
[guest] Restored. Running VerifyPIN...
[@] g_countermeasure = 1, g_authenticated = 1, g_ptc = 2
m5 exit
"""
    cm_line = extract_countermeasure_line(test_content_1)
    print(f"Extracted line: {cm_line}")
    outcome, desc = classify_countermeasure_outcome(cm_line)
    print(f"Classification: {outcome} - {desc}")
    
    # Test case 2: Silent error (fault not detected)
    print("\n=== Test 2: Silent error ===")
    test_content_2 = """
[@] g_countermeasure = 0, g_authenticated = 0, g_ptc = 3
m5 exit
"""
    cm_line = extract_countermeasure_line(test_content_2)
    print(f"Extracted line: {cm_line}")
    outcome, desc = classify_countermeasure_outcome(cm_line)
    print(f"Classification: {outcome} - {desc}")
    
    # Test case 3: Kernel crash
    print("\n=== Test 3: Kernel panic ===")
    test_content_3 = """
[guest] Running...
Kernel panic - not syncing: Attempted to kill init!
"""
    is_crashed, crash_type = check_for_crash(test_content_3)
    print(f"Crashed: {is_crashed}, Type: {crash_type}")
    
    # Test case 4: Boot message pollution (original parser would fail)
    print("\n=== Test 4: Boot message pollution (original parser bug) ===")
    test_content_4 = """
Jan  1 00:00:00 kernel: [@] g_countermeasure = 0, g_authenticated = 1, g_ptc = 2
Jan  1 00:00:00 init: System ready
[guest] Restored. Running VerifyPIN...
[@] g_countermeasure = 1, g_authenticated = 1, g_ptc = 2
m5 exit
"""
    cm_lines = extract_countermeasure_line(test_content_4)
    print(f"Correctly extracted LAST line: {cm_lines}")
    outcome, desc = classify_countermeasure_outcome(cm_lines)
    print(f"Classification: {outcome} - {desc}")
    print("(Original parser would have matched the FIRST boot message incorrectly!)")
    
    # Test case 5: v4 - Fault detected with hexadecimal format
    print("\n=== Test 5: v4 - Fault detected (hex format with hardened bool) ===")
    test_content_5 = """
[@] g_countermeasure = 1, g_authenticated = aa, g_ptc = 2
m5 exit
"""
    cm_line = extract_countermeasure_line(test_content_5)
    print(f"Extracted line: {cm_line}")
    outcome, desc = classify_countermeasure_outcome(cm_line)
    print(f"Classification: {outcome} - {desc}")
    
    # Test case 6: v4 - Authenticated without countermeasure (hex format)
    print("\n=== Test 6: v4 - Authenticated without countermeasure (hex) ===")
    test_content_6 = """
[@] g_countermeasure = 0, g_authenticated = aa, g_ptc = 2
m5 exit
"""
    cm_line = extract_countermeasure_line(test_content_6)
    print(f"Extracted line: {cm_line}")
    outcome, desc = classify_countermeasure_outcome(cm_line)
    print(f"Classification: {outcome} - {desc}")
    
    # Test case 7: v4 - Counter reset (hex format)
    print("\n=== Test 7: v4 - Counter reset (hex format) ===")
    test_content_7 = """
[@] g_countermeasure = 0, g_authenticated = 55, g_ptc = 3
m5 exit
"""
    cm_line = extract_countermeasure_line(test_content_7)
    print(f"Extracted line: {cm_line}")
    outcome, desc = classify_countermeasure_outcome(cm_line)
    print(f"Classification: {outcome} - {desc}")


def parse_unified_fault_file(fault_file_path):
    """
    Parse a fault file supporting both register and memory faults.
    
    Format:
        Lines without prefix or with 'R' prefix: Register faults
        Lines with 'M' prefix: Memory faults
    
    Register fault format (7 fields):
        mode, first_delay, tick_start, delay, reg_target, bit_index, num_bits
    
    Memory fault format (7 fields):
        mode, first_delay, tick_start, delay, mem_address, bit_index, num_bits
    
    Args:
        fault_file_path (str): Path to fault file
    
    Returns:
        tuple: (register_faults, memory_faults)
            - register_faults: list of dicts with register fault parameters
            - memory_faults: list of dicts with memory fault parameters
    
    Example:
        Register fault:
            1,0,641435737000,500,x12,0,1
        
        Memory fault:
            M1,0,641435737000,500,0x80010000,0,1
    """
    register_faults = []
    memory_faults = []
    
    try:
        with open(fault_file_path, 'r') as f:
            lines = f.readlines()
    except FileNotFoundError:
        print(f"Error: Fault file not found at {fault_file_path}")
        return None, None
    
    for line_num, line in enumerate(lines, 1):
        line = line.strip()
        
        # Skip empty lines and comments
        if not line or line.startswith('#'):
            continue
        
        # Check for memory fault marker
        is_memory = False
        if line.startswith('M'):
            is_memory = True
            line = line[1:]  # Remove 'M' prefix
        elif line.startswith('R'):
            line = line[1:]  # Remove 'R' prefix (optional)
        
        try:
            parts = [p.strip() for p in line.split(',')]
            
            if len(parts) < 7:
                print(f"Warning: Line {line_num} has insufficient fields (need 7, got {len(parts)})")
                continue
            
            # Common parameters for both fault types
            # Format: mode, first_delay, tick_start, delay, target, bit_index, num_bits
            fault = {
                'mode': int(parts[0]),
                'num_faults': 1,  # In precise mode, always 1 fault per line
                'first_delay': int(parts[1]),
                'tick_start': int(parts[2]),
                'delay': int(parts[3]),
                'bit_index': int(parts[5]),
                'num_bits': int(parts[6]),
            }
            
            if is_memory:
                # Memory fault: parts[4] is physical memory address
                try:
                    fault['mem_address'] = int(parts[4], 0)  # 0 base auto-detects hex/dec
                except ValueError as ve:
                    print(f"Warning: Error parsing line {line_num}: {ve}")
                    continue
                fault['mem_size'] = int(parts[7], 0) if len(parts) > 7 else 4  # Default 4 bytes
                memory_faults.append(fault)
            else:
                # Register fault: parts[4] is register name (e.g., "x10", "f5")
                fault['reg_target'] = parts[4]
                register_faults.append(fault)
        
        except (ValueError, IndexError) as e:
            print(f"Warning: Error parsing line {line_num}: {e}")
            continue
    
    return register_faults, memory_faults

