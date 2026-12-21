'use strict';
// SMS-DELIVER in the same format as desktop/linux/usb_sms.py. Never read a
// slot in mark-as-read mode just to refresh the dashboard.
import * as fs from 'fs';
const gsm = ["@", "£", "$", "¥", "è", "é", "ù", "ì", "ò", "Ç", "\n", "Ø", "ø", "\r", "Å", "å", "Δ", "_", "Φ", "Γ", "Λ", "Ω", "Π", "Ψ", "Σ", "Θ", "Ξ", "\u001b", "Æ", "æ", "ß", "É", " ", "!", "\"", "#", "¤", "%", "&", "'", "(", ")", "*", "+", ",", "-", ".", "/", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", ":", ";", "<", "=", ">", "?", "¡", "A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "R", "S", "T", "U", "V", "W", "X", "Y", "Z", "Ä", "Ö", "Ñ", "Ü", "§", "¿", "a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p", "q", "r", "s", "t", "u", "v", "w", "x", "y", "z", "ä", "ö", "ñ", "ü", "à"];
const escape = {'10':'\f','20':'^','40':'{','41':'}','47':'\\','60':'[','61':'~','62':']','64':'|','101':'€'};

function septets(data, start, count) {
	if (count < 0 || (start+count)*7 > length(data)*8) return null;
	let text = '', esc = false;
	for (let i = start; i < start+count; i++) {
		let pos = (i*7)>>3, n = ((data[pos] | ((data[pos+1] || 0)<<8)) >> ((i*7)%8)) & 127;
		if (esc) { text += escape[''+n] || '�'; esc = false; }
		else if (n == 27) esc = true;
		else text += gsm[n];
	}
	return text;
}

function deliver(hex, size) {
	if (length(hex) < 4 || length(hex) > 512 || length(hex) % 2 || !match(hex, /^[a-fA-F0-9]+$/)) return null;
	let data = [];
	for (let i = 0; i < length(hex); i+=2) push(data, int(substr(hex,i,2),16));
	let d = slice(data, 1 + data[0]);
	if (length(d) != size || size < 13 || (d[0] & 3)) return null;
	let pos = 3 + ((d[1]+1)>>1), kind = d[2]&112;
	if (pos+10 > size) return null;
	let origin = slice(d,3,pos), sender = '';
	if (kind == 80) sender = septets(origin,0,int(d[1]*4/7));
	else {
		for (let b in origin) sender += sprintf('%x%x', b&15,b>>4);
		sender = (kind == 16 ? '+' : '') + substr(sender,0,d[1]);
	}
	let clock = [];
	for (let b in slice(d,pos+2,pos+8)) push(clock,(b&15)*10+(b>>4));
	let z = d[pos+8];
	let item = { sender, timestamp:sprintf('20%02d-%02d-%02d %02d:%02d',clock[0],clock[1],clock[2],clock[3],clock[4]),
		tz: ((z&7)*10+(z>>4))*((z&8) ? -15 : 15) };
	let dcs = d[pos+1], n = d[pos+9], body = slice(d,pos+10), header = 0;
	if (d[0]&64) {
		header = 1+body[0];
		if (!length(body) || header > length(body)) return null;
		for (let i=1; i<header;) {
			let key=body[i], len=body[i+1];
			if (i+2+len>header) return null;
			if ((key==0 && len==3) || (key==8 && len==4)) {
				item.reference = key==0 ? body[i+2] : body[i+2]*256+body[i+3];
				item.total = body[i+len];
				item.part = body[i+len+1];
				if (!item.part || item.part>item.total) return null;
			}
			i+=2+len;
		}
	}
	if (dcs<64 && (dcs&32)) return null;
	if ((dcs&240)==224 || (dcs<128 && (dcs&12)==8)) {
		if (n<header || n>length(body) || ((n-header)&1)) return null;
		item.content = '';
		for (let i=header; i<n; i+=2) {
			let code = body[i]*256+body[i+1];
			if (code>=55296 && code<56320 && i+3<n && body[i+2]>=220 && body[i+2]<224) {
				code = 65536+(code-55296)*1024+(body[i+2]-220)*256+body[i+3];
				i+=2;
			}
			item.content += uchr(code>=55296 && code<57344 ? 65533 : code);
		}
	} else if ((dcs<128 && !(dcs&12)) || (dcs&224)==192 || (dcs&252)==240) {
		let start = int((header*8+6)/7);
		item.content = septets(body,start,n-start);
	} else return null;
	return item.content == null ? null : item;
}

let lines = split(trim(replace(fs.stdin.read('all'), /\r/g, '')), '\n');
let store, used, capacity, pdu = false, records = {}, msg = [], ids = {};
if (pop(lines) != 'OK') exit(1);
for (let i=0; i<length(lines); i++) {
	let m = match(lines[i], /^\+CPMS: *"([A-Z]{2})", *([0-9]+), *([0-9]+),/);
	if (m) { store=m[1]; used=int(m[2]); capacity=int(m[3]); continue; }
	if (match(lines[i], /^\+CMGF: *0$/)) pdu = true;
	if (index(lines[i], '+CMGL:') != 0) continue;
	m = match(lines[i], /^\+CMGL: *([0-9]+), *([0-3]), *("")?, *([0-9]+)$/);
	if (!m || records[m[1]] || i+1>=length(lines)) exit(1);
	let hex = trim(lines[++i]);
	records[m[1]] = true;
	if (int(m[2])>1) continue;
	let item = deliver(hex,int(m[4]));
	if (!item) continue;
	let hash = 0, key = store+':'+m[1]+':'+hex;
	for (let j=0; j<length(key); j++) hash = (hash*257+ord(key,j))%8796093022151;
	item.index = ''+(hash+1);
	if (ids[item.index]) exit(1);
	ids[item.index] = store + ' ' + m[1] + ' ' + hex;
	item.native_read = int(m[2]);
	push(msg,item);
}
if (!pdu || !capacity || used>capacity || length(keys(records))!=used) exit(1);
if (!length(ARGV)) {
	print({store,used,capacity,msg},'\n');
	exit(0);
}
let action = shift(ARGV);
if ((action != 'markread' && action != 'delete') || !length(ARGV)) exit(1);
let ok = [], failed = [];
for (let id in ARGV) {
	let record = ids[id];
	delete ids[id];
	if (!record) { push(failed,id); continue; }
	let pipe = fs.popen('LD_LIBRARY_PATH=/opt/telstra/lib /usr/share/5gmodem/fg360-mipc '+action,'w');
	if (!pipe) { push(failed,id); continue; }
	pipe.write(record+'\n');
	push(pipe.close()==0 ? ok : failed,id);
}
print({success:!length(failed),ok,failed},'\n');
if (length(failed)) exit(1);
