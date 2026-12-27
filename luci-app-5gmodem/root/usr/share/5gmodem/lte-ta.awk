# Only accept the serving LTE record. The channel and PCI come from the
# primary profile, independently of this optional measurement.
BEGIN { FS="," }
function hex(s,  n,i,d) {
    sub(/^0[xX]/,"",s)
    if (length(s)>8 || s !~ /^[0-9a-fA-F]+$/) return -1
    for (i=1;i<=length(s);i++) {
        d=index("0123456789ABCDEF",toupper(substr(s,i,1)))-1
        n=16*n+d
    }
    return n
}
function show(cid,e,p,ta) {
    if (cid>0 && cid<268435455 && e>=0 && e<=262143 && p>=0 && p<=503 &&
        ch ~ /^[0-9]+$/ && pci ~ /^[0-9]+$/ && ch+0==e && pci+0==p && ta>0 && ta<=1282)
        print int(ta*78.125+0.5)
}
/^\+XMCI: *4,/ {
    gsub(/[" \r]/,"")
    if (NF==14 && $13 ~ /^0[xX]/) show(hex($5),hex($7),hex($6),hex($13))
    exit
}
/^\+ECELL:/ {
    sub(/^\+ECELL: */,"")
    gsub(/[" \r]/,"")
    if ($1 !~ /^[1-9][0-9]*$/ || ($2!="7" && $2!="13") || $7 !~ /^[0-9]+$/ || $12 !~ /^[0-9]+$/) exit
    if (NF==1+15*$1 && $16 ~ /^[0-9]+$/)
        show(hex($3),$16+0,$7+0,$12+0)
    # Older MediaTek reports have no EARFCN. Only use their own first
    # cell when it is also the source of the displayed CID and PCI.
    else if (short_ecell && NF==1+13*$1 && hex($3)==cid_now) {
        ch=0
        show(hex($3),0,$7+0,$12+0)
    }
    exit
}
