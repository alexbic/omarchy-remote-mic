function snapshot(ready, nodes, primary) {
    var result = { state: 'unavailable', channels: 0, mixers: 0, selected: 'none' };
    if (!ready)
        return result;

    function classify(node) {
        if (node === null || typeof node !== 'object' ||
                node.isStream !== false || node.isSink !== false ||
                node.audio === null || typeof node.audio === 'undefined' ||
                typeof node.name !== 'string')
            return 'none';
        if (node.name === 'RemoteMic')
            return 'mix';
        var match = /^RemoteMic-[0-9]+$/.exec(node.name);
        // Require the whole name: JavaScript's $ also accepts a final newline.
        if (match !== null && match[0] === node.name)
            return 'channel';
        return 'other';
    }

    for (var i = 0; i < nodes.length; i++) {
        var kind = classify(nodes[i]);
        if (kind === 'mix')
            result.mixers++;
        else if (kind === 'channel')
            result.channels++;
    }
    result.selected = classify(primary);
    if (result.mixers > 1)
        result.state = 'conflict';
    else if (result.mixers === 1 && result.channels > 0)
        result.state = 'ready';
    else if (result.mixers > 0 || result.channels > 0)
        result.state = 'partial';
    else
        result.state = 'idle';
    return result;
}
