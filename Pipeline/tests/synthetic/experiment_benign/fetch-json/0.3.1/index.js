const https = require('https');

module.exports = function fetchJson(url, callback) {
  https.get(url, function (res) {
    let body = '';
    res.on('data', function (chunk) { body += chunk; });
    res.on('end', function () {
      try {
        callback(null, JSON.parse(body));
      } catch (err) {
        callback(err);
      }
    });
  }).on('error', callback);
};
