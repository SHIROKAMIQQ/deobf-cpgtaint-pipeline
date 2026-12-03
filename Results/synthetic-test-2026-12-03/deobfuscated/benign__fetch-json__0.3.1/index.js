'use strict';
var https = require('https');
module.exports = function fetchJson(url, callback)
    /* Called:undefined | Scope Closed:false| writes:false*/
    {
        https.get(url, function (res)
            /* Called:undefined | Scope Closed:true*/
            {
                var body = '';
                res.on('data', function (chunk)
                    /* Called:undefined | Scope Closed:true*/
                    {
                        body = '' + chunk;
                    });
                res.on('end', function ()
                    /* Called:undefined | Scope Closed:false| writes:false*/
                    {
                        try {
                            callback(null, JSON.parse(body));
                        } catch (err) {
                            callback(err);
                        }
                    });
            }).on('error', callback);
    };