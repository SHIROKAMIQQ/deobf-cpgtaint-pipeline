'use strict';
var fs = require('fs');
var path = require('path');
function load()
    /*Scope Closed:false | writes:true*/
    {
        var env = process.env.NODE_ENV || 'development';
        var file = path.join(__dirname, 'config', (process.env.NODE_ENV || 'development') + '.json');
        var config = JSON.parse(fs.readFileSync(file, 'utf8'));
        if (process.env.PORT) {
            config.port = parseInt(process.env.PORT, 10);
        }
        return config;
    }
module.exports = { load: load };