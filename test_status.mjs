import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('./Status.js', import.meta.url), 'utf8');
function load() {
    const context = vm.createContext({});
    vm.runInContext(source, context, { filename: 'Status.js' });
    return context;
}
function node(name, overrides = {}) {
    return Object.freeze({ name, isStream: false, isSink: false, audio: {}, ...overrides });
}
function check(context, ready, nodes, primary, expected) {
    const result = context.snapshot(ready, nodes, primary);
    assert.deepEqual(Object.keys(result).sort(), ['channels', 'mixers', 'selected', 'state']);
    assert.equal(Object.getPrototypeOf(result), vm.runInContext('Object.prototype', context));
    assert.deepEqual(JSON.parse(JSON.stringify(result)), expected);
    return result;
}
const expected = (state, channels = 0, mixers = 0, selected = 'none') =>
    ({ state, channels, mixers, selected });

test('not ready returns zeroes without inspecting inputs', () => {
    const context = load();
    const unreadable = new Proxy({}, { get() { throw new Error('input read'); } });
    check(context, false, unreadable, unreadable, expected('unavailable'));
});

test('idle, partial, ready and conflict transitions reflect current nodes', () => {
    const context = load();
    const mixer = node('RemoteMic');
    const channel = node('RemoteMic-1');
    check(context, true, [], null, expected('idle'));
    check(context, true, [mixer], mixer, expected('partial', 0, 1, 'mix'));
    check(context, true, [channel], channel, expected('partial', 1, 0, 'channel'));
    check(context, true, [mixer, channel], mixer, expected('ready', 1, 1, 'mix'));
    check(context, true, [mixer, node('RemoteMic'), channel], channel,
        expected('conflict', 1, 2, 'channel'));
    check(context, true, [mixer, node('RemoteMic')], null, expected('conflict', 0, 2));
    check(context, true, [], null, expected('idle'));
});

test('only exact case-sensitive names and digit-only channel suffixes count', () => {
    const context = load();
    const lookalikes = ['remotemic', 'REMOTEMIC', 'RemoteMic ', ' RemoteMic',
        'RemoteMic-', 'RemoteMic-1x', 'RemoteMic-1.0', 'RemoteMic-+1',
        'RemoteMic--1', 'RemoteMic-١', 'RemoteMic-1\n', 'xRemoteMic-1'];
    check(context, true, lookalikes.map(name => node(name)), null, expected('idle'));
    check(context, true, [node('RemoteMic'), ...['0', '01', '123'].map(s => node('RemoteMic-' + s))],
        null, expected('ready', 3, 1));
    for (const name of lookalikes)
        check(context, true, [], node(name), expected('idle', 0, 0, 'other'));
});

test('streams, sinks, non-audio and malformed entries do not count', () => {
    const context = load();
    const invalid = [null, undefined, false, 0, 'RemoteMic', {},
        node('RemoteMic', { isStream: true }), node('RemoteMic-1', { isSink: true }),
        node('RemoteMic', { audio: null }), node('RemoteMic-2', { audio: undefined }),
        node('RemoteMic', { isStream: undefined }), node('RemoteMic', { isSink: undefined }),
        node(null), node(123), node({ toString() { throw new Error('coercion'); } })];
    check(context, true, invalid, null, expected('idle'));
    for (const primary of invalid)
        check(context, true, [], primary, expected('idle'));
    check(context, true, [], node('PhysicalMic'), expected('idle', 0, 0, 'other'));
});

test('description and properties are never read, including on primary', () => {
    const context = load();
    const mixer = { name: 'RemoteMic', isStream: false, isSink: false, audio: {} };
    for (const key of ['description', 'properties'])
        Object.defineProperty(mixer, key, { get() { throw new Error(key + ' read'); } });
    Object.freeze(mixer);
    check(context, true, Object.freeze([mixer, node('RemoteMic-9')]), mixer,
        expected('ready', 1, 1, 'mix'));
});

test('selection follows primary, never inferred from relevant nodes', () => {
    const context = load();
    const nodes = Object.freeze([node('RemoteMic'), node('RemoteMic-1')]);
    check(context, true, nodes, null, expected('ready', 1, 1));
    check(context, true, nodes, node('PhysicalMic'), expected('ready', 1, 1, 'other'));
    check(context, true, nodes, nodes[1], expected('ready', 1, 1, 'channel'));
});

test('no leaked globals, cached state, input mutation or shared result objects', () => {
    const context = load();
    assert.deepEqual(Object.keys(context), ['snapshot']);
    const nodes = Object.freeze([node('RemoteMic'), node('RemoteMic-1')]);
    const first = check(context, true, nodes, nodes[0], expected('ready', 1, 1, 'mix'));
    first.channels = 999;
    const second = check(context, true, nodes, nodes[0], expected('ready', 1, 1, 'mix'));
    assert.notEqual(first, second);
    check(context, false, nodes, nodes[0], expected('unavailable'));
    check(context, true, [], null, expected('idle'));
    assert.deepEqual(Object.keys(context), ['snapshot']);
    check(load(), true, [], null, expected('idle'));
});
