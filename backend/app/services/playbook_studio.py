import re
from typing import Any, Dict, List

PLAYBOOK_TEMPLATES: List[Dict[str, Any]] = [
    {
        "id": "linux_system_audit",
        "name": "Linux System Audit",
        "category": "audits",
        "os_compatibility": "linux",
        "description": "Collect OS, kernel, architecture, and memory facts on Linux hosts.",
        "content": "---\n- name: Linux System Audit\n  hosts: all\n  gather_facts: true\n  tasks:\n    - name: Report system facts\n      ansible.builtin.debug:\n        msg: \"{{ ansible_hostname }} | {{ ansible_distribution }} {{ ansible_distribution_version }} | Kernel {{ ansible_kernel }}\"\n",
    },
    {
        "id": "windows_system_audit",
        "name": "Windows System Audit",
        "category": "audits",
        "os_compatibility": "windows",
        "description": "Collect OS and architecture facts on Windows hosts.",
        "content": "---\n- name: Windows System Audit\n  hosts: all\n  gather_facts: true\n  tasks:\n    - name: Report Windows facts\n      ansible.builtin.debug:\n        msg: \"{{ ansible_hostname }} | {{ ansible_os_name | default('Windows') }}\"\n",
    },
    {
        "id": "disk_usage_report",
        "name": "Disk Usage Report",
        "category": "audits",
        "os_compatibility": "linux",
        "description": "Check filesystem disk usage across Linux servers.",
        "content": "---\n- name: Disk Usage Report\n  hosts: all\n  gather_facts: false\n  tasks:\n    - name: Check disk space\n      ansible.builtin.command: df -h\n      changed_when: false\n      register: df_out\n    - name: Print disk usage\n      ansible.builtin.debug:\n        var: df_out.stdout_lines\n",
    },
    {
        "id": "memory_cpu_info",
        "name": "Memory and CPU Information",
        "category": "audits",
        "os_compatibility": "linux",
        "description": "Report total memory and vCPU count.",
        "content": "---\n- name: Memory and CPU Information\n  hosts: all\n  gather_facts: true\n  tasks:\n    - name: Display CPU and RAM\n      ansible.builtin.debug:\n        msg: \"vCPUs={{ ansible_processor_vcpus | default('?') }}, RAM_MB={{ ansible_memtotal_mb | default('?') }}\"\n",
    },
    {
        "id": "service_status_report",
        "name": "Service Status Report",
        "category": "audits",
        "os_compatibility": "linux",
        "description": "Gather service facts and check target service state.",
        "content": "---\n- name: Service Status Report\n  hosts: all\n  gather_facts: false\n  vars:\n    service_name: ssh\n  tasks:\n    - name: Gather service facts\n      ansible.builtin.service_facts:\n    - name: Report service state\n      ansible.builtin.debug:\n        msg: \"{{ service_name }}: {{ ansible_facts.services[service_name + '.service'].state | default('not found') }}\"\n",
    },
    {
        "id": "package_installation",
        "name": "Package Installation (APT)",
        "category": "linux",
        "os_compatibility": "linux",
        "description": "Install an approved package on Ubuntu/Debian servers.",
        "content": "---\n- name: Install Package\n  hosts: all\n  become: true\n  vars:\n    package_name: nginx\n  tasks:\n    - name: Ensure package is installed\n      ansible.builtin.apt:\n        name: \"{{ package_name }}\"\n        state: present\n        update_cache: true\n",
    },
    {
        "id": "user_management",
        "name": "Linux User Management",
        "category": "linux",
        "os_compatibility": "linux",
        "description": "Ensure a local user exists on Linux hosts.",
        "content": "---\n- name: Ensure Local User\n  hosts: all\n  become: true\n  vars:\n    target_user: opsuser\n  tasks:\n    - name: Create user\n      ansible.builtin.user:\n        name: \"{{ target_user }}\"\n        state: present\n        shell: /bin/bash\n",
    },
    {
        "id": "security_config_audit",
        "name": "Security Configuration Audit",
        "category": "audits",
        "os_compatibility": "linux",
        "description": "Check SSHd configuration and firewall status (read-only).",
        "content": "---\n- name: Security Configuration Audit\n  hosts: all\n  gather_facts: false\n  tasks:\n    - name: Check sshd_config PermitRootLogin\n      ansible.builtin.command: grep -i '^PermitRootLogin' /etc/ssh/sshd_config\n      changed_when: false\n      failed_when: false\n      register: sshd_root\n    - name: Display result\n      ansible.builtin.debug:\n        var: sshd_root.stdout_lines\n",
    },
]

DANGEROUS_PATTERNS = [
    (re.compile(r"\brm\s+-rf\b", re.IGNORECASE), "Recursive force delete (rm -rf)"),
    (re.compile(r"\bmkfs\b", re.IGNORECASE), "Filesystem format (mkfs)"),
    (re.compile(r"\bdd\s+if=", re.IGNORECASE), "Raw disk write (dd)"),
    (re.compile(r"\b(shutdown|poweroff|reboot)\b", re.IGNORECASE), "System shutdown/reboot"),
    (re.compile(r"\buserdel\b", re.IGNORECASE), "User deletion (userdel)"),
]


def detect_dangerous_tasks(content: str) -> List[str]:
    warnings: List[str] = []
    for idx, line in enumerate(content.splitlines(), start=1):
        for pat, desc in DANGEROUS_PATTERNS:
            if pat.search(line):
                warnings.append(f"Line {idx}: {desc}")
    return warnings


def generate_playbook_from_prompt(prompt: str, os_type: str = "linux") -> Dict[str, Any]:
    lower = prompt.lower()
    if "nginx" in lower:
        tpl = next(t for t in PLAYBOOK_TEMPLATES if t["id"] == "package_installation")
        return {"name": "install_nginx", "category": "linux", "os_compatibility": "linux", "content": tpl["content"], "warnings": []}
    if "disk" in lower:
        tpl = next(t for t in PLAYBOOK_TEMPLATES if t["id"] == "disk_usage_report")
        return {"name": "disk_usage_audit", "category": "audits", "os_compatibility": "linux", "content": tpl["content"], "warnings": []}
    if "windows" in lower or os_type.lower() == "windows":
        tpl = next(t for t in PLAYBOOK_TEMPLATES if t["id"] == "windows_system_audit")
        return {"name": "windows_audit_draft", "category": "audits", "os_compatibility": "windows", "content": tpl["content"], "warnings": []}
    if "user" in lower:
        tpl = next(t for t in PLAYBOOK_TEMPLATES if t["id"] == "user_management")
        return {"name": "create_local_user", "category": "linux", "os_compatibility": "linux", "content": tpl["content"], "warnings": []}
    if "service" in lower:
        tpl = next(t for t in PLAYBOOK_TEMPLATES if t["id"] == "service_status_report")
        return {"name": "service_status_audit", "category": "audits", "os_compatibility": "linux", "content": tpl["content"], "warnings": []}

    tpl = next(t for t in PLAYBOOK_TEMPLATES if t["id"] == "linux_system_audit")
    return {"name": "system_info_audit", "category": "audits", "os_compatibility": os_type, "content": tpl["content"], "warnings": []}


def get_recommendations(os_type: str = "linux") -> List[Dict[str, str]]:
    os_lower = os_type.lower()
    if "win" in os_lower:
        return [
            {"title": "Windows Service Audit", "template_id": "windows_system_audit", "reason": "Verify critical Windows services and host health.", "os": "windows"},
            {"title": "Windows System Information", "template_id": "windows_system_audit", "reason": "Collect OS version and architecture facts.", "os": "windows"},
        ]
    return [
        {"title": "Disk Space Audit", "template_id": "disk_usage_report", "reason": "Prevent disk-full outages on Linux servers.", "os": "linux"},
        {"title": "Service Monitoring Check", "template_id": "service_status_report", "reason": "Verify SSH and core daemon availability.", "os": "linux"},
        {"title": "Memory & CPU Report", "template_id": "memory_cpu_info", "reason": "Track resource capacity across Linux hosts.", "os": "linux"},
        {"title": "Security Configuration Audit", "template_id": "security_config_audit", "reason": "Check SSHd hardening settings (read-only).", "os": "linux"},
    ]
