'use strict';

export function measurements(row) {
	// Explicit display fields only. Keep local identifiers and routing private.
	let fields = split(
		'signal csq rssi rsrp rsrq sinr rscp ecio pci earfcn pband pmimo pmod pulbw pulmimo pulmod bandwidth ulcc ' +
		'rxdiv antports mtherm mtemp temps battery battery_charging txpower pathloss bs_distance ' +
		'cqi ri uecat maxdl maxul ambrdl ambrul qci volte ims_registration enbid cid_dec cid_hex tac_dec tac_hex ' +
		'tac_h tac_d lac_dec lac_hex conn_time conn_time_sec registration registration_cs state ' +
		'simslot roaming mode operator_mcc operator_mnc home_mcc home_mnc firmware ' +
		'conn_time_since tx_idle gps_radio_limit sim_state waiting_sim', ' ');
	let values = {};
	for (let k, v in row)
		if ((index(fields, k) >= 0 || match(k, /^s[1-8](band|pci|earfcn|mimo|mod|ulbw|ulmimo|ulmod|antports|state|rsrp|rsrq|sinr|rssi|bw)$/)) &&
		    index(['string','int','double','bool'], type(v)) >= 0)
			values[k] = v;
	return values;
};
