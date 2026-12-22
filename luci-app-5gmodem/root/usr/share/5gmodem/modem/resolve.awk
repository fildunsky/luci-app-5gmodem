# Shared by BusyBox ash and the Linux adapter. Only catalog literals may
# become handler names. USB strings and AT replies arrive as data via ENVIRON.
function clean(s) {
    s = toupper(s)
    gsub(/[^A-Z0-9]/, "", s)
    return s
}
function suffix(s, tail) {
    return length(tail) && length(s) >= length(tail) && substr(s, length(s)-length(tail)+1) == tail
}
function applies(rule,    i,j,n,m,terms,pair,opt,ok) {
    if (rule == "-") return 1
    n = split(rule, terms, ",")
    for (i = 1; i <= n; i++) {
        split(terms[i], pair, "=")
        m = split(pair[2], opt, /[|]/)
        ok = 0
        for (j = 1; j <= m; j++) {
            if (pair[1] == "model") ok = index(model,clean(opt[j]))
            else if (pair[1] == "firmware") ok = index(firmware,clean(opt[j])) == 1
            else ok = (pair[1] in ctx && ctx[pair[1]] == opt[j])
            if (ok) break
        }
        if (!ok) return 0
    }
    return 1
}
function choose(s,    i,n,v,tag,base,score,best,rank,ties,shorts,bases,identity) {
    if ("exact_vendor" in fields) {
        identity = model != "" ? model : product
        sub(/^CGMM/, "", identity)
    }
    n = split(s, v, ",")
    for (i = 1; i <= n; i++) {
        base = v[i]
        sub(/-[^-]+$/, "", base)
        bases[i] = clean(base)
        if (bases[i] != clean(v[i])) shorts[bases[i]] = 1
    }
    for (i = 1; i <= n; i++) {
        tag = clean(v[i])
        base = bases[i]
        score = 0
        # Shared USB IDs can include unrelated devices. Never infer an
        # exact variant from a suffix, revision or partial model.
        if ("exact_vendor" in fields) {
            if (identity != tag && identity != (clean(fields["exact_vendor"]) tag)) continue
            score = 400
        }
        # A normalized full name can also be another model's short name
        # (EM12-G and EM12G-MSFT). Keep the literal spelling decisive,
        # but let an ambiguous EM12G descriptor fall through to CGMM/CGMR.
        else if (suffix(model,tag) && (!(tag in shorts) || index(toupper(ENVIRON["CAT_MODEL"]),toupper(v[i])))) score = 400
        else if (suffix(product,tag) && (!(tag in shorts) || index(toupper(ENVIRON["CAT_PRODUCT"]),toupper(v[i])))) score = 300
        else if (index(firmware,tag) == 1 && (suffix(model,base) || suffix(product,base))) score = 200
        else if (suffix(model,tag)) score = 100
        # Short CGMM replies are usable only if the base has one known
        # regional profile and there is no generic handler or conflicting revision.
        else if (!("bands" in fields) && suffix(model,base) && !firmware) score = 100
        if (!score) continue
        if (score > 100) score += length(tag)
        if (score > rank) { rank = score; best = v[i]; ties = 0 }
        else if (score == rank) ties++
    }
    if (!ties && best != "") {
        fields["bands"] = (("base_variant" in fields) && best == fields["base_variant"] ? code : code best)
        fields["variant"] = best
        if (rank == 100) fields["short_model"] = 1
    }
}
BEGIN {
    id = ENVIRON["CAT_KEY"]
    split(id, part, "/")
    code = substr(part[2],1,8)
    vendor = (part[1] == "usb" ? "vendor/" substr(code,1,4) : "")
    model = clean(ENVIRON["CAT_MODEL"])
    product = clean(ENVIRON["CAT_PRODUCT"])
    firmware = clean(ENVIRON["CAT_REV"])
    sub(/^CGMR/, "", firmware)
    sub(/^REVISION/, "", firmware)
    ctx["module"] = model
    sub(/^(CGMM)?(QUALCOMM|FOXCONN)?/, "", ctx["module"])
    if (ENVIRON["CAT_FAMILY"] == "compal") ctx["module"] = ""
    ctx["proto"] = ENVIRON["CAT_PROTO"]
    ctx["owner"] = ENVIRON["CAT_OWNER"]
    ctx["product"] = ENVIRON["CAT_PRODUCT"]
    ctx["family"] = ENVIRON["CAT_FAMILY"]
    # A generic Qualcomm product is common in the debug and RNDIS compositions.
    # An explicit family or a known different module takes precedence.
    if (!ctx["family"] && (model " " product) !~ /T99W175|T99W368|MV31|DW5930/ &&
        ((model " " product) ~ /SG500M2|RXMG1|VOS5G|TRICASCADE/ ||
         firmware ~ /^(RXMG1|SG500M2)/)) ctx["family"] = "compal"
    want = ENVIRON["CAT_FIELD"]
}
!NF || /^#/ { next }
$1 != vendor && $1 != id { next }
!applies($2) { next }
{
    for (i=3; i<=NF; i++) {
        split($i, kv, "=")
        fields[kv[1]] = kv[2]
        if (kv[1] == "web") fields["web_exact"] = ($1 == id ? 1 : 0)
    }
}
END {
    if ("variants" in fields) {
        variants = fields["variants"]
        if ("base_variant" in fields) variants = variants "," fields["base_variant"]
        choose(variants)
    }
    if (want == "web_rule") {
        if ("web" in fields) print fields["web_exact"] "," fields["web"]
    } else if (want != "") {
        if (want in fields) print fields[want]
    } else {
        for (k in fields) print k "=" fields[k]
    }
}
