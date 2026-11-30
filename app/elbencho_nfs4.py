"""NFSv4: its own mount point and elbencho settings beside the NFSv3 ones (config sections mount_nfs4, elbencho_nfs4).

The view is the same one, so NFSv4 uses another folder in it (elbencho-nfs4/) and never touches NFSv3's files. Every
benchmark first checks that the mount point really is an NFSv4 mount. The defaults and presets are built in, so sites
created before 1.9.0 have them too; only what the user changes is written to config.yaml.
"""
from __future__ import annotations

_M, _E = "${mount_nfs4.mount_point}", "${elbencho_nfs4.dir}"
MOUNT = {
    "mount_point": "/mnt/vast-nfs4", "export_path": "${vars.view_path}",
    "options": "proto=tcp,vers=4.1,nconnect=8",
    "command": "mount -t nfs -o ${mount_nfs4.options} ${tenant_vip.start}:${mount_nfs4.export_path} ${mount_nfs4.mount_point}",
    "read_ahead_kb": 16384,
    "read_ahead_command": f'DEV=$(mountpoint -d {_M}) && echo ${{mount_nfs4.read_ahead_kb}} > /sys/class/bdi/$DEV/read_ahead_kb && '
                          'echo "read_ahead_kb for $DEV = $(cat /sys/class/bdi/$DEV/read_ahead_kb)"',
}
ELBENCHO = {
    "dir": _M + "/elbencho-nfs4/${client.name}",
    "threads": 32, "dirs": 1, "files": 8, "file_size": "4g", "block_size": "1m", "flags": "--direct",
    "idle_before_read_seconds": 30,
    "options": "-t ${elbencho_nfs4.threads} -n ${elbencho_nfs4.dirs} -N ${elbencho_nfs4.files} -s ${elbencho_nfs4.file_size} "
               "-b ${elbencho_nfs4.block_size} ${elbencho_nfs4.flags}",
    "check_mount": f'[ "$(findmnt -n -o FSTYPE -M "{_M}" | tail -1)" = nfs4 ] || {{ echo "{_M} is not an NFSv4 mount - run Mount NFSv4 first"; exit 1; }}',
    "mkdir_command": f'mkdir -p "{_E}"',
    "write_command": f'elbencho --nolive -w -d ${{elbencho_nfs4.options}} "{_E}"',
    "read_command": f'elbencho --nolive -r ${{elbencho_nfs4.options}} "{_E}"',
    "cleanup_command": f'elbencho --nolive -F -D -t ${{elbencho_nfs4.threads}} -n ${{elbencho_nfs4.dirs}} -N ${{elbencho_nfs4.files}} "{_E}"',
    "delete_command": f'case "{_E}" in "{_M}"/elbencho-nfs4/?*) ;; *) echo "refusing to delete {_E}: not inside {_M}/elbencho-nfs4/"; exit 1;; esac; '
                      f'if [ -d "{_E}" ]; then echo "deleting {_E} ($(du -sh "{_E}" | cut -f1))"; rm -rf -- "{_E}" && echo "deleted"; '
                      f'else echo "nothing to delete: {_E} does not exist"; fi',
}
_c = "${elbencho_nfs4.%s}"
_bench = {"proto": "nfs4", "menu": "Performance Test", "results": True}
GROUPS = [
    {"id": "mount_nfs4", "label": "Mount NFSv4", "menu": "File System", "commands": [
        f'if grep -qs " {_M} " /proc/mounts; then echo "{_M} is still mounted - unmounting it first"; umount -f "{_M}" 2>/dev/null || umount -l "{_M}"; fi',
        f"mkdir -p {_M}", "${mount_nfs4.command}", f'findmnt -n -o SOURCE,FSTYPE,OPTIONS -M "{_M}"']},
    {"id": "mount_status_nfs4", "label": "Mount Status NFSv4", "menu": "File System", "sudo": False, "commands": [
        {"display": f"check the NFSv4 mount at {_M}", "run":
            f'M="{_M}"; if ! findmnt -M "$M" >/dev/null; then echo "RESULT: NOT MOUNTED - nothing is mounted at $M (run Mount NFSv4)"; exit 1; fi\n'
            'findmnt -n -o SOURCE,FSTYPE,OPTIONS -M "$M"\n'
            '[ "$(findmnt -n -o FSTYPE -M "$M" | tail -1)" = nfs4 ] || { echo "RESULT: mounted, but not as NFSv4"; exit 1; }\n'
            'if timeout 5 stat -t "$M" >/dev/null 2>&1; then echo "RESULT: mounted as NFSv4 and responding"; '
            'else echo "RESULT: mounted but NOT responding"; exit 1; fi'}]},
    {"id": "readahead_nfs4", "label": "Set Read-ahead NFSv4", "menu": "File System", "commands": ["${mount_nfs4.read_ahead_command}"]},
    {"id": "unmount_nfs4", "label": "Unmount NFSv4", "menu": "File System", "commands": [
        f'umount "{_M}" 2>/dev/null || umount -f "{_M}" 2>/dev/null || umount -l "{_M}"']},
    {"id": "elbencho_nfs4_write", "label": "Elbencho NFSv4 Write", **_bench,
     "commands": [_c % "check_mount", _c % "mkdir_command", _c % "write_command"]},
    {"id": "elbencho_nfs4_read", "label": "Elbencho NFSv4 Read", **_bench,
     "commands": [_c % "check_mount", _c % "read_command"]},
    {"id": "elbencho_nfs4", "label": "Elbencho NFSv4 Auto Write/Read", **_bench, "delay_between_commands_seconds": 5,
     "commands": [_c % "check_mount", _c % "mkdir_command", _c % "write_command",
                  {"wait": _c % "idle_before_read_seconds", "label": "idle before read"}, _c % "read_command", _c % "cleanup_command"]},
    {"id": "elbencho_nfs4_delete", "label": "Delete Elbencho NFSv4 Files", "menu": "Utilities",
     "confirm": "Deletes all NFSv4 elbencho files of the ticked clients on the VAST view (each client's folder under "
                "<NFSv4 mount point>/elbencho-nfs4/). This cannot be undone.",
     "commands": [_c % "check_mount", _c % "delete_command"]},
]
