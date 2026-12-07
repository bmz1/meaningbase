/**
 * meaningbase Embed SDK — zero-dependency script loader for any web app.
 *
 * Usage:
 *   <script src="https://your-meaningbase-host/embed.js"></script>
 *   <script>
 *     const drawer = Meaningbase.drawer({
 *       hostUrl: 'https://your-meaningbase-host',
 *       token: '<scoped-jwt>',
 *       versionId: '<published-version-id>',
 *       theme: 'light',
 *       accent: '#4f46e5',
 *       side: 'right',
 *       shortcut: 'mod+k',
 *       onTokenExpired: async () => fetchFreshToken(),
 *     });
 *     drawer.open();
 *   </script>
 */
;(function (global) {
  'use strict'

  function detectDefaultHost() {
    var script = document.currentScript
    if (script && script.src) {
      try {
        return new URL(script.src).origin
      } catch {
        // Fallback to current origin
      }
    }
    return window.location.origin
  }

  var DEFAULT_HOST = detectDefaultHost()

  function buildEmbedUrl(hostUrl, mode, opts) {
    var base = (hostUrl || DEFAULT_HOST).replace(/\/$/, '')
    var params = new URLSearchParams()
    params.set('mode', mode)
    if (opts.versionId) params.set('version', opts.versionId)
    if (opts.theme) params.set('theme', opts.theme)
    if (opts.accent) params.set('accent', opts.accent)
    if (opts.radius) params.set('radius', opts.radius)
    if (opts.title) params.set('title', opts.title)
    if (opts.hideSql !== undefined) params.set('hideSql', String(opts.hideSql))
    if (opts.hideTrace !== undefined) params.set('hideTrace', String(opts.hideTrace))
    if (opts.hideBranding !== undefined) params.set('hideBranding', String(opts.hideBranding))
    return base + '/embed?' + params.toString()
  }

  function resolveOrigin(hostUrl) {
    try {
      return new URL(hostUrl || DEFAULT_HOST).origin
    } catch {
      return '*'
    }
  }

  function createIframeController(mode, opts, callbacks) {
    var state = Object.assign({}, opts)
    var targetOrigin = resolveOrigin(state.hostUrl)
    var iframe = document.createElement('iframe')
    iframe.src = buildEmbedUrl(state.hostUrl, mode, state)
    iframe.title = state.title || 'meaningbase Data Assistant'
    iframe.allow = 'clipboard-write'
    iframe.style.width = '100%'
    iframe.style.height = '100%'
    iframe.style.border = '0'
    iframe.style.display = 'block'
    iframe.style.background = 'transparent'

    var isReady = false

    function sendInit() {
      if (!iframe.contentWindow || !state.token) return
      iframe.contentWindow.postMessage(
        {
          type: 'meaningbase:init',
          token: state.token,
          versionId: state.versionId,
          mode: mode,
          theme: state.theme,
          accent: state.accent,
          radius: state.radius,
          title: state.title,
          welcomeTitle: state.welcomeTitle,
          welcomeMessage: state.welcomeMessage,
          placeholder: state.placeholder,
          logoUrl: state.logoUrl,
          hideSql: state.hideSql,
          hideTrace: state.hideTrace,
          hideBranding: state.hideBranding,
          expanded: Boolean(state.expanded),
          starterQuestions: state.starterQuestions,
        },
        targetOrigin,
      )
    }

    function onMessage(event) {
      if (event.source !== iframe.contentWindow) return
      if (targetOrigin !== '*' && event.origin !== targetOrigin) return
      var data = event.data
      if (!data || typeof data !== 'object') return

      if (data.type === 'meaningbase:ready') {
        isReady = true
        sendInit()
      } else if (data.type === 'meaningbase:close') {
        if (callbacks.onClose) callbacks.onClose()
      } else if (data.type === 'meaningbase:toggle_expand') {
        state.expanded = Boolean(data.expanded)
        if (callbacks.onToggleExpand) callbacks.onToggleExpand(state.expanded)
      } else if (data.type === 'meaningbase:token_expired') {
        if (typeof state.onTokenExpired === 'function') {
          void Promise.resolve(state.onTokenExpired())
            .then(function (freshToken) {
              if (typeof freshToken === 'string' && freshToken.trim()) {
                state.token = freshToken.trim()
                if (iframe.contentWindow) {
                  iframe.contentWindow.postMessage(
                    { type: 'meaningbase:token', token: state.token },
                    targetOrigin,
                  )
                }
              }
            })
            .catch(function () {
              // Host app handles token refresh failures
            })
        }
      } else if (data.type === 'meaningbase:answered') {
        if (typeof state.onAnswered === 'function') state.onAnswered(data.question)
      }
    }

    window.addEventListener('message', onMessage)

    return {
      iframe: iframe,
      setToken: function (nextToken) {
        state.token = nextToken
        if (isReady && iframe.contentWindow) {
          iframe.contentWindow.postMessage(
            { type: 'meaningbase:token', token: nextToken },
            targetOrigin,
          )
        }
      },
      updateConfig: function (patch) {
        Object.assign(state, patch)
        if (isReady) sendInit()
      },
      destroy: function () {
        window.removeEventListener('message', onMessage)
      },
    }
  }

  function inline(target, opts) {
    var container = typeof target === 'string' ? document.querySelector(target) : target
    if (!container) throw new Error('Meaningbase.inline: container element not found')
    var ctrl = createIframeController('inline', opts || {}, {})
    container.innerHTML = ''
    container.appendChild(ctrl.iframe)
    return {
      setToken: function (nextToken) {
        ctrl.setToken(nextToken)
      },
      updateConfig: function (patch) {
        ctrl.updateConfig(patch)
      },
      destroy: function () {
        ctrl.destroy()
        if (ctrl.iframe.parentNode) ctrl.iframe.parentNode.removeChild(ctrl.iframe)
      },
    }
  }

  function drawer(opts) {
    var config = Object.assign(
      {
        side: 'right',
        width: 460,
        expandedWidth: 760,
        backdrop: true,
        zIndex: 9999,
      },
      opts || {},
    )

    var isOpen = false
    var isExpanded = false
    var side = config.side === 'left' ? 'left' : 'right'

    var root = document.createElement('div')
    root.style.position = 'fixed'
    root.style.inset = '0'
    root.style.zIndex = String(config.zIndex)
    root.style.pointerEvents = 'none'
    root.style.opacity = '0'
    root.style.transition = 'opacity 200ms ease'

    var backdrop = document.createElement('div')
    backdrop.style.position = 'absolute'
    backdrop.style.inset = '0'
    backdrop.style.background = config.backdrop ? 'rgba(0,0,0,0.35)' : 'transparent'
    backdrop.style.backdropFilter = config.backdrop ? 'blur(2px)' : 'none'
    backdrop.addEventListener('click', function () {
      close()
    })
    root.appendChild(backdrop)

    var panel = document.createElement('div')
    panel.style.position = 'fixed'
    panel.style.top = '0'
    panel.style.bottom = '0'
    panel.style[side] = '0'
    panel.style.width = 'min(100vw, ' + config.width + 'px)'
    panel.style.background = config.theme === 'dark' ? '#0b0d12' : '#ffffff'
    panel.style.boxShadow = '0 24px 60px rgba(0,0,0,0.22)'
    panel.style.transform = side === 'right' ? 'translateX(100%)' : 'translateX(-100%)'
    panel.style.transition = 'transform 240ms cubic-bezier(0.16, 1, 0.3, 1), width 220ms ease'
    root.appendChild(panel)

    var ctrl = createIframeController('drawer', config, {
      onClose: close,
      onToggleExpand: function (nextExpanded) {
        isExpanded = nextExpanded
        panel.style.width =
          'min(100vw, ' + (isExpanded ? config.expandedWidth : config.width) + 'px)'
      },
    })
    panel.appendChild(ctrl.iframe)
    document.body.appendChild(root)

    function open() {
      isOpen = true
      root.style.pointerEvents = 'auto'
      root.style.opacity = '1'
      panel.style.transform = 'translateX(0)'
    }

    function close() {
      isOpen = false
      root.style.pointerEvents = 'none'
      root.style.opacity = '0'
      panel.style.transform = side === 'right' ? 'translateX(100%)' : 'translateX(-100%)'
    }

    function toggle() {
      if (isOpen) close()
      else open()
    }

    function onKeyDown(e) {
      if (e.key === 'Escape' && isOpen) {
        close()
      } else if (
        config.shortcut === 'mod+k' &&
        (e.metaKey || e.ctrlKey) &&
        e.key.toLowerCase() === 'k'
      ) {
        e.preventDefault()
        toggle()
      }
    }
    window.addEventListener('keydown', onKeyDown)

    return {
      open: open,
      close: close,
      toggle: toggle,
      setToken: function (nextToken) {
        ctrl.setToken(nextToken)
      },
      updateConfig: function (patch) {
        ctrl.updateConfig(patch)
      },
      destroy: function () {
        window.removeEventListener('keydown', onKeyDown)
        ctrl.destroy()
        if (root.parentNode) root.parentNode.removeChild(root)
      },
    }
  }

  function popup(opts) {
    var config = Object.assign(
      {
        position: 'bottom-right',
        launcherLabel: 'Ask AI',
        accent: '#4f46e5',
        zIndex: 9999,
      },
      opts || {},
    )
    var isOpen = false
    var docked = false
    var side = config.position === 'bottom-left' ? 'left' : 'right'

    var panel = document.createElement('div')
    panel.style.position = 'fixed'
    panel.style.zIndex = String(config.zIndex)
    panel.style.overflow = 'hidden'
    panel.style.boxShadow = '0 24px 60px rgba(0,0,0,0.22)'
    panel.style.background = config.theme === 'dark' ? '#0b0d12' : '#ffffff'
    panel.style.transition = 'all 220ms cubic-bezier(0.16, 1, 0.3, 1)'

    function applyGeometry() {
      if (docked) {
        panel.style.top = '0'
        panel.style.bottom = '0'
        panel.style[side] = '0'
        panel.style.width = 'min(100vw, 540px)'
        panel.style.height = '100dvh'
        panel.style.borderRadius = '0'
      } else {
        panel.style.top = 'auto'
        panel.style.bottom = '76px'
        panel.style[side] = '20px'
        panel.style.width = 'min(calc(100vw - 24px), 420px)'
        panel.style.height = 'min(78dvh, 640px)'
        panel.style.borderRadius = '16px'
      }
      panel.style.opacity = isOpen ? '1' : '0'
      panel.style.pointerEvents = isOpen ? 'auto' : 'none'
      panel.style.transform = isOpen ? 'translateY(0) scale(1)' : 'translateY(12px) scale(0.96)'
    }

    var ctrl = createIframeController('popup', config, {
      onClose: close,
      onToggleExpand: function (next) {
        docked = next
        applyGeometry()
      },
    })
    panel.appendChild(ctrl.iframe)
    applyGeometry()
    document.body.appendChild(panel)

    var launcher = document.createElement('button')
    launcher.type = 'button'
    launcher.textContent = config.launcherLabel
    launcher.style.position = 'fixed'
    launcher.style.bottom = '20px'
    launcher.style[side] = '20px'
    launcher.style.zIndex = String(config.zIndex)
    launcher.style.background = config.accent
    launcher.style.color = '#ffffff'
    launcher.style.border = '0'
    launcher.style.borderRadius = '9999px'
    launcher.style.padding = '10px 18px'
    launcher.style.fontFamily = 'system-ui, -apple-system, sans-serif'
    launcher.style.fontSize = '14px'
    launcher.style.fontWeight = '600'
    launcher.style.cursor = 'pointer'
    launcher.style.boxShadow = '0 10px 30px rgba(0,0,0,0.18)'
    launcher.addEventListener('click', toggle)
    document.body.appendChild(launcher)

    function open() {
      isOpen = true
      launcher.textContent = 'Close'
      applyGeometry()
    }

    function close() {
      isOpen = false
      launcher.textContent = config.launcherLabel
      applyGeometry()
    }

    function toggle() {
      if (isOpen) close()
      else open()
    }

    function onKeyDown(e) {
      if (e.key === 'Escape' && isOpen) close()
    }
    window.addEventListener('keydown', onKeyDown)

    return {
      open: open,
      close: close,
      toggle: toggle,
      setToken: function (nextToken) {
        ctrl.setToken(nextToken)
      },
      updateConfig: function (patch) {
        ctrl.updateConfig(patch)
      },
      destroy: function () {
        window.removeEventListener('keydown', onKeyDown)
        ctrl.destroy()
        if (panel.parentNode) panel.parentNode.removeChild(panel)
        if (launcher.parentNode) launcher.parentNode.removeChild(launcher)
      },
    }
  }

  global.Meaningbase = {
    inline: inline,
    drawer: drawer,
    popup: popup,
  }
})(window)
