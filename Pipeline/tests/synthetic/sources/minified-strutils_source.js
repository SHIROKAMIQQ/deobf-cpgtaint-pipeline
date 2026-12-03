function camelCase(str) {
  return str.toLowerCase().replace(/[-_\s]+(.)/g, function (_, c) { return c.toUpperCase(); });
}
function kebabCase(str) {
  return str.replace(/([a-z])([A-Z])/g, '$1-$2').replace(/[\s_]+/g, '-').toLowerCase();
}
function truncate(str, max) {
  return str.length > max ? str.slice(0, max - 1) + '…' : str;
}
module.exports = { camelCase: camelCase, kebabCase: kebabCase, truncate: truncate };
