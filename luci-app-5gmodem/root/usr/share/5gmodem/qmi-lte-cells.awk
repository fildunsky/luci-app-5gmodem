# qmicli --nas-get-cell-location-info, after lte-earfcn.tsv. The serving
# channel and PCI may be present even when no serving measurements follow.
FILENAME != "-" { lo[++nb]=$1; hi[nb]=$2; bands[nb]=$3; next }
function key(ch, p) {
    return ch SUBSEP p
}
function band(ch, i) {
    for (i=1; i<=nb; i++) if (lo[i]+0 <= ch && ch <= hi[i]+0) return bands[i]
    return ""
}
function emit(ch, p, serving, k, extra) {
    k=key(ch,p)
    extra = serving && dist ? sprintf(",\"bs_distance\":%d",dist) : ""
    if (serving && cid) extra=extra sprintf(",\"id\":%d",cid)
    if (serving && tac) extra=extra sprintf(",\"tac\":%d",tac)
    printf "%s{\"band\":\"%s\",\"earfcn\":\"%s\",\"pci\":\"%s\",\"rsrp\":\"%s\",\"rsrq\":\"%s\",\"rssi\":\"%s\",\"serving\":%d%s}", (nout++ ? "," : ""),band(ch),ch,p,rp[k],rq[k],ri[k],serving,extra
}
# mbimcli --ms-query-base-stations-info (via mbim-proxy). Keep the same
# cell contract as NAS. Only accept decimal fields inside LTE blocks.
/^LTE Serving cell:[[:space:]]*$/ { ms=1; dist=0; next }
/^Neighboring LTE cells:/ { if (ms) ms=2; next }
/^[^ \t]/ { ms=0 }
ms {
    field=$0
    sub(/^[ \t]+/,"",field)
    sub(/[ \t]*:.*/,"",field)
    n=$0
    sub(/^[^:]*:[ \t]*/,"",n)
    sub(/[ \t].*/,"",n)
    # MBIM LTE TimingAdvance is an index, not the GSM bit-period field.
    if (ms==1 && field=="Timing advance" && $0 ~ /:[ \t]*[0-9]+[ \t]*$/ && n+0>0 && n+0<=255)
        dist=int(n*78.125+0.5)
    if (field=="Provider id" || field=="Cell id") {
        ch=p=""
        if (ms==1 && field=="Cell id" && n ~ /^[0-9]+$/ && n+0>0 && n+0<268435456) cid=n+0
    } else if (field=="EARFCN") {
        ch=(n ~ /^[0-9]+$/ && n+0<=262143) ? n+0 : ""
        p=""
    } else if (field=="Physical cell id" && ch!="" && n ~ /^[0-9]+$/ && n+0<=503) {
        p=n+0
        if (ms==1) { sc=ch; sp=p }
        k=key(ch,p)
        if (!(k in seen)) { seen[k]=1; channels[++nc]=ch; ids[nc]=p }
    } else if (field=="TAC" && ms==1 && n ~ /^[0-9]+$/ && n+0<65535) tac=n+0
    else if (p!="" && n ~ /^-?[0-9]+([.][0-9]+)?$/) {
        if (field=="RSRP" && n+0>=-160 && n+0<=-20) rp[k]=n
        if (field=="RSRQ" && n+0>=-50 && n+0<=0) rq[k]=n
    }
    next
}
# qmicli prints the LTE value in microseconds outside the cell blocks.
/^LTE Timing Advance:/ {
    split($0,v,"'")
    dist=($0 ~ /^LTE Timing Advance: *'[0-9]+' us[ \t]*$/ && v[2]+0>0 && v[2]+0<=668) ? v[2]*150 : 0
    next
}
/^Intrafrequency LTE Info/ { sec=1; ch=p=""; next }
/^Interfrequency LTE Info/ { sec=2; ch=p=""; next }
/^[^ \t]/ { sec=0 }
!sec { next }
/Frequency \[/ { ch=p=""; next }
/Cell \[/ { p=""; next }
{
    field=$0
    sub(/^[ \t]+/,"",field)
    sub(/:.*/,"",field)
    split($0,v,"'")
    n=v[2]
    if (field=="EUTRA Absolute RF Channel Number") {
        ch=p=""
        if (n ~ /^[0-9]+$/ && n+0<=262143) ch=n+0
        if (sec==1) sc=ch
    } else if (field=="Serving Cell ID" && sec==1) {
        sp=(n ~ /^[0-9]+$/ && n+0<=503) ? n+0 : ""
    } else if (field=="Physical Cell ID") {
        p=""
        if (ch=="" || n !~ /^[0-9]+$/ || n+0>503) next
        p=n+0
        k=key(ch,p)
        if (!(k in seen)) { seen[k]=1; channels[++nc]=ch; ids[nc]=p }
    } else if (p!="" && n ~ /^-?[0-9]+([.][0-9]+)?$/) {
        if (field=="RSRP" && n+0>=-160 && n+0<=-20) rp[k]=n
        if (field=="RSRQ" && n+0>=-50 && n+0<=0) rq[k]=n
        if (field=="RSSI" && n+0>=-130 && n+0<=0) ri[k]=n
    }
}
END {
    if (sc=="" || sp=="") exit
    if (distance_only) {
        printf "%s|%s|%s",sc,sp,(dist ? dist : "")
        exit
    }
    emit(sc,sp,1)
    for (i=1; i<=nc; i++)
        if (sc!=channels[i] || sp!=ids[i]) emit(channels[i],ids[i],0)
}
