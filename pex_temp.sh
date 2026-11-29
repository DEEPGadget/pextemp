#!/bin/bash
# pex_temp.sh - read Broadcom PEX89000 (Atlas) PCIe switch temperatures (read-only).
# Each switch's management endpoint (mpt3sas, 1000:00b2) exposes a SES enclosure
# ("BROADCOM RDK") with 5 temperature sensors and 3 voltage sensors.
#
#   pex_temp.sh            table: switch, upstream port, NUMA, 5 temps (C), max, voltages
#   pex_temp.sh --max      one integer: hottest sensor over all switches (for fan control)
#   pex_temp.sh --csv      one CSV line per switch: epoch,switch,upstream,t1..t5,max
#   pex_temp.sh --watch N  print the table every N seconds
# Needs root (SG_IO on /dev/sgN) and sg3-utils.

# optional labels: PEX_NAMES="53=A,6a=C" (upstream bus=label); default label is the bus number
declare -A NAME=()
for kv in ${PEX_NAMES//,/ }; do NAME[${kv%%=*}]=${kv#*=}; done

read_one() {  # $1 = /dev/sgN ; prints "t1 t2 t3 t4 t5|v1 v2 v3"
	sg_ses -p es -j "$1" 2>/dev/null | awk '
		/^TempSense[0-9]+ /   { sec = "t" } /^VoltageSense[0-9]+ / { sec = "v" }
		/^[A-Za-z]+InSubEnclsr/ { sec = "" }
		sec == "t" && /Temperature=/ { sub(/.*Temperature=/, ""); sub(/ C.*/, ""); t = t " " $0; sec = "" }
		sec == "v" && /Voltage: /    { sub(/.*Voltage: /, ""); sub(/ volts.*/, ""); v = v " " $0; sec = "" }
		END { print substr(t, 2) "|" substr(v, 2) }'
}

switches() {  # lines: sgdev upstream_bus numa
	for sg in /sys/class/scsi_generic/sg*; do
		dev=$(readlink -f "$sg/device")
		[ "$(cat "$dev/vendor" 2>/dev/null | tr -d ' ')" = BROADCOM ] || continue
		[ "$(cat "$dev/model" 2>/dev/null | tr -d ' ')" = RDK ] || continue
		bdfs=$(echo "$dev" | grep -o '[0-9a-f]\{4\}:[0-9a-f]\{2\}:[0-9a-f]\{2\}\.[0-9]')
		ep=$(echo "$bdfs" | tail -1)   # management endpoint
		up=$ep                          # switch upstream port = first Broadcom PCI bridge on the path
		for b in $bdfs; do
			if [ "$(cat /sys/bus/pci/devices/$b/vendor)" = 0x1000 ] && grep -q '^0x0604' /sys/bus/pci/devices/$b/class; then up=$b; break; fi
		done
		echo "/dev/$(basename "$sg") $(echo "$up" | cut -d: -f2) $(cat /sys/bus/pci/devices/$ep/numa_node)"
	done | sort -k2
}

table() {
	printf "%-6s %-9s %-4s %-24s %-4s %s\n" switch upstream numa "temps (C)" max "volts"
	while read -r sg up numa; do
		IFS='|' read -r t v <<< "$(read_one "$sg")"
		max=$(echo $t | tr ' ' '\n' | sort -n | tail -1)
		printf "%-6s %-9s %-4s %-24s %-4s %s\n" "${NAME[$up]:-$up}" "$up:00.0" "$numa" "$t" "$max" "$v"
	done < <(switches)
}

case "$1" in
	--max) while read -r sg up numa; do read_one "$sg" | cut -d'|' -f1; done < <(switches) |
	       tr ' ' '\n' | grep -E '^[0-9]+$' | sort -n | tail -1 ;;
	--csv) now=$(date +%s)
	       while read -r sg up numa; do
	         IFS='|' read -r t v <<< "$(read_one "$sg")"
	         max=$(echo $t | tr ' ' '\n' | sort -n | tail -1)
	         echo "$now,${NAME[$up]:-$up},$up,$(echo $t | tr ' ' ','),$max"
	       done < <(switches) ;;
	--watch) while :; do date +%T; table; echo; sleep "${2:-5}"; done ;;
	*) table ;;
esac
