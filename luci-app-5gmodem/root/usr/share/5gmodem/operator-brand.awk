# Read only the SIM prefix and already available hints on stdin. Prefer a named
# provider over identifiers and a dedicated APN over no evidence at all.
function norm(s) {
    s = tolower(s)
    gsub(/é/, "e", s)
    gsub(/[^a-z0-9]/, "", s)
    sub(/(lte|[345]g)$/, "", s)
    return s
}
BEGIN {
    FS = "[|]"
}
FILENAME == "-" {
    if (NR != 1) next
    split($0, fields, "\t")
    prefix = fields[1]
    spn = norm(fields[2])
    gid = toupper(fields[3])
    gsub(/[: ]/, "", gid)
    apn = tolower(fields[4])
    next
}
/^#/ || NF < 3 { next }
{
    count = split($2, names, ",")
    # Keep network names as fallbacks. Only a specific SIM brand overrides
    # a shared network. An SPN may identify a brand even without a GID.
    for (i = 1; i <= count; i++) {
        if (spn != "" && norm(names[i]) == spn) {
            if (!$3 || $1 == "boost") { print names[1]; found = 1; exit }
            if (index(" " $3 " ", " " substr(prefix,1,6) " ")) host = names[1]
        }
    }
    count = split($4, rules, " ")
    for (i = 1; i <= count; i++) {
        split(rules[i], r, ":")
        if (index(prefix, r[1]) != 1) continue
        if ((r[2] == "gid" && gid == r[3]) ||
            (r[2] == "imsi" && index(prefix, r[3]) == 1)) exact = names[1]
        if (r[2] == "apn" && apn == r[3]) hint = names[1]
    }
}
END {
    if (!found && (exact || hint || host)) print (exact ? exact : (hint ? hint : host))
}
