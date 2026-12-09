import React, { useRef, useState } from 'react';
import { AuthError, DEMO_AUTH, checkFields, logIn, logOut, signUp, useSession } from './auth';
import { useLists } from './userLists';

const FIELDS = {
  login: [
    { key: 'email', label: '이메일', type: 'email', autoComplete: 'email' },
    { key: 'password', label: '비밀번호', type: 'password', autoComplete: 'current-password' },
  ],
  signup: [
    { key: 'name', label: '이름', type: 'text', autoComplete: 'name', hint: '화면에 ‘○○님’으로 보여요.' },
    { key: 'email', label: '이메일', type: 'email', autoComplete: 'email' },
    { key: 'password', label: '비밀번호', type: 'password', autoComplete: 'new-password', hint: '8자 이상으로 정해 주세요.' },
    { key: 'confirm', label: '비밀번호 확인', type: 'password', autoComplete: 'new-password' },
  ],
};

// Only go back to a screen inside this app.
const safeNext = next => (/^#(?!login|signup)[\w/-]*$/.test(next ?? '') ? next : '#heatmap');

export default function AuthPage({ mode, next }) {
  const signup = mode === 'signup';
  const current = useSession();
  const { favorites, cart } = useLists();
  const [values, setValues] = useState({ name: '', email: '', password: '', confirm: '' });
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState('');
  const [busy, setBusy] = useState(false);
  const [reveal, setReveal] = useState(false);
  const inputs = useRef({});
  const destination = safeNext(next);
  const nextQuery = next ? '?next=' + encodeURIComponent(next) : '';

  if (current?.user) {
    return (
      <section className="ap-auth" aria-labelledby="ap-auth-title">
        <h2 id="ap-auth-title" className="ap-title">{current.user.name}님으로 로그인돼 있어요</h2>
        <p className="ap-lead">다른 계정으로 바꾸려면 먼저 로그아웃해 주세요.</p>
        <div className="ap-actions">
          <a className="ap-primary" href={destination}>하던 화면으로 가기</a>
          <button type="button" className="ap-chip" onClick={logOut}>로그아웃</button>
        </div>
      </section>
    );
  }

  function change(key, value) {
    setValues(prev => ({ ...prev, [key]: value }));
    if (errors[key]) setErrors(prev => ({ ...prev, [key]: undefined }));
  }

  async function submit(event) {
    event.preventDefault();
    const found = checkFields(mode, values);
    setErrors(found);
    setFormError('');
    const first = FIELDS[mode].find(field => found[field.key]);
    if (first) {
      inputs.current[first.key]?.focus();
      return;
    }
    setBusy(true);
    try {
      await (signup ? signUp(values) : logIn(values));
      location.hash = destination;
    } catch (error) {
      setFormError(error instanceof AuthError ? error.message : '처리하지 못했어요. 잠시 뒤 다시 시도해 주세요.');
      setBusy(false);
    }
  }

  const moving = favorites.length + cart.length > 0;
  return (
    <section className="ap-auth" aria-labelledby="ap-auth-title">
      <div>
        <h2 id="ap-auth-title" className="ap-title">{signup ? '회원가입' : '로그인'}</h2>
        <p className="ap-lead">
          {DEMO_AUTH
            ? (signup ? '가입하면 즐겨찾기와 장바구니를 계정에 저장할 수 있어요.' : '즐겨찾기와 장바구니를 계정에 저장해요.')
            : (signup
              ? '가입하면 즐겨찾기와 장바구니가 계정에 저장돼요. 다른 컴퓨터에서 로그인해도 그대로 볼 수 있어요.'
              : '로그인하면 계정에 저장한 즐겨찾기와 장바구니를 어느 브라우저에서든 볼 수 있어요.')}
        </p>
      </div>
      {moving && (
        <p className="ap-note">
          지금 담아 둔 즐겨찾기 {favorites.length}개와 장바구니 {cart.length}개는 {signup ? '가입' : '로그인'}하면 계정으로 옮겨져요.
        </p>
      )}
      <form className="ap-form" onSubmit={submit} noValidate>
        {FIELDS[mode].map(field => {
          const id = `ap-${mode}-${field.key}`;
          const error = errors[field.key];
          const password = field.type === 'password';
          const describedBy = [field.hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(' ') || undefined;
          return (
            <div key={field.key} className="ap-field">
              <label htmlFor={id}>{field.label}</label>
              <div className="ap-input-wrap">
                <input id={id} ref={node => { inputs.current[field.key] = node; }}
                  type={password && reveal ? 'text' : field.type} autoComplete={field.autoComplete}
                  className={password ? 'has-reveal' : undefined} value={values[field.key]}
                  aria-invalid={error ? 'true' : undefined} aria-describedby={describedBy}
                  onChange={event => change(field.key, event.target.value)} />
                {password && (
                  <button type="button" className="ap-reveal" aria-pressed={reveal}
                    aria-label={`${field.label} 보기`} onClick={() => setReveal(on => !on)}>
                    {reveal ? '숨기기' : '보기'}
                  </button>
                )}
              </div>
              {field.hint && <p id={`${id}-hint`} className="ap-field-hint">{field.hint}</p>}
              {error && <p id={`${id}-error`} className="ap-field-error">{error}</p>}
            </div>
          );
        })}
        {formError && <p className="ap-form-error" role="alert">{formError}</p>}
        <button type="submit" className="ap-primary ap-submit" disabled={busy}>
          {busy ? (signup ? '가입하는 중…' : '로그인하는 중…') : (signup ? '가입하기' : '로그인')}
        </button>
      </form>
      <p className="ap-switch">
        {signup ? '이미 가입했나요? ' : '계정이 없나요? '}
        <a href={(signup ? '#login' : '#signup') + nextQuery}>{signup ? '로그인' : '회원가입'}</a>
      </p>
      {DEMO_AUTH && (
        <p className="ap-demo-note">
          예시 로그인이에요. 계정은 이 브라우저에만 저장되니, 실제로 쓰는 비밀번호는 넣지 마세요.
        </p>
      )}
    </section>
  );
}
