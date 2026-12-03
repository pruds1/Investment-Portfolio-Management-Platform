export class ApiError extends Error {
  constructor(status, detail) {
    const message = typeof detail === "string" ? detail : "Request failed";
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });
  if (response.status === 204) {
    return null;
  }
  const text = await response.text();
  let body = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = { detail: text };
    }
  }
  if (!response.ok) {
    const detail = body && body.detail !== undefined ? body.detail : response.statusText;
    const message = typeof detail === "string" ? detail : JSON.stringify(detail);
    throw new ApiError(response.status, message);
  }
  return body;
}

export const api = {
  me: () => request("/api/me"),
  login: (email, password) =>
    request("/api/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  register: (email, name, password) =>
    request("/api/users", { method: "POST", body: JSON.stringify({ email, name, password }) }),
  logout: () => request("/api/logout", { method: "POST" }),
  instruments: () => request("/api/instruments"),
  portfolios: () => request("/api/portfolios"),
  createPortfolio: (payload) =>
    request("/api/portfolios", { method: "POST", body: JSON.stringify(payload) }),
  analytics: (id, params) => request(`/api/portfolios/${id}/analytics?${params}`),
  frontier: (id, params) => request(`/api/portfolios/${id}/frontier?${params}`),
  transactions: (id) => request(`/api/portfolios/${id}/transactions`),
  trade: (id, payload) =>
    request(`/api/portfolios/${id}/transactions`, { method: "POST", body: JSON.stringify(payload) }),
  rebalance: (id, payload) =>
    request(`/api/portfolios/${id}/rebalance`, { method: "POST", body: JSON.stringify(payload) }),
};
