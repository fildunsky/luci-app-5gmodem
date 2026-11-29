# Print the first matching Internetometer download and upload URLs, one per line.
BEGIN {
	host = "https://[a-zA-Z0-9.-]+\\.cdn\\.yandex\\.net/[A-Za-z0-9_-]+"
	query = "\\?[A-Za-z0-9._~%&=:/-]+"
}
{
	if (download == "" && match($0, host "/probes/50mb" query))
		download = substr($0, RSTART, RLENGTH)
	rest = $0
	while (upload == "" && match(rest, host "/upload" query)) {
		url = substr(rest, RSTART, RLENGTH)
		rest = substr(rest, RSTART + RLENGTH)
		if (url !~ /timeout=/)
			upload = url
	}
}
END {
	print download
	print upload
}
