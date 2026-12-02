'use strict';
'require view';
'require rpc';
'require poll';

const getStatus = rpc.declare({
    object: 'm28c.fan',
    method: 'status',
    reject: true,
    expect: { '': {} }
});

return view.extend({
    load() {
        return getStatus().catch(() => null);
    },

    render(initialStatus) {
        const temperature = E('td', { 'class': 'td' });
        const pwm = E('td', { 'class': 'td' });
        const stage = E('td', { 'class': 'td' });
        const error = E('p', { 'class': 'alert-message warning', 'role': 'status' }, '风扇状态暂时无法读取。');

        function update(status) {
            const unavailable = '暂不可读';
            const actualPwm = status?.pwm;
            const actualStage = status?.stage;
            temperature.textContent = Number.isFinite(status?.temperature)
                ? `${(status.temperature / 1000).toFixed(1)} °C` : unavailable;
            pwm.textContent = Number.isInteger(actualPwm)
                ? `${actualPwm} / 255（${Math.round(actualPwm * 100 / 255)}%）` : unavailable;
            if (actualPwm === 0)
                stage.textContent = '0 档（停转）';
            else if (Number.isInteger(actualStage))
                stage.textContent = `${actualStage} 档`;
            else
                stage.textContent = Number.isInteger(actualPwm) ? '未匹配档位' : unavailable;
            error.hidden = status != null;
        }

        update(initialStatus);
        poll.add(() => getStatus().then(update, () => update(null)), 2);

        return E('div', [
            E('h2', '风扇状态'),
            error,
            E('table', { 'class': 'table' }, [
                E('tr', { 'class': 'tr' }, [ E('td', { 'class': 'td' }, 'SoC 温度'), temperature ]),
                E('tr', { 'class': 'tr' }, [ E('td', { 'class': 'td' }, 'PWM 占空比'), pwm ]),
                E('tr', { 'class': 'tr' }, [ E('td', { 'class': 'td' }, '当前档位'), stage ])
            ])
        ]);
    },

    handleSaveApply: null,
    handleSave: null,
    handleReset: null
});
