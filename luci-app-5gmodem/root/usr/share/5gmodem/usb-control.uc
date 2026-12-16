'use strict';
import { pairing } from './usb-pair.uc';
if (index(['issue','revoke','list','cancel'], ARGV[0]) < 0) exit(1);
printf('%J\n', pairing(ARGV[0], { id: ARGV[1] }));
