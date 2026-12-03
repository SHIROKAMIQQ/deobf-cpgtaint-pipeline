const fs = require('fs');
const path = require('path');

function load() {
  const env = process.env.NODE_ENV || 'development';
  const file = path.join(__dirname, 'config', env + '.json');
  const config = JSON.parse(fs.readFileSync(file, 'utf8'));
  if (process.env.PORT) {
    config.port = parseInt(process.env.PORT, 10);
  }
  return config;
}

module.exports = { load };
