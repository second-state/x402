import { createWalletClient, custom } from "viem";
import { baseSepolia, base } from "viem/chains";
import { x402Client } from "@x402/core/client";
import { x402HTTPClient, encodePaymentSignatureHeader } from "@x402/core/http";
import { ExactEvmScheme, registerExactEvmScheme } from "@x402/evm/exact/client";
import { toClientEvmSigner } from "@x402/evm";

// Map chain IDs to viem chain objects
const CHAIN_MAP = {
  84532: baseSepolia,
  8453: base,
};

// Map network name strings to chain IDs
const NETWORK_NAME_MAP = {
  "base-sepolia": 84532,
  "base": 8453,
};

/**
 * WalletManager handles MetaMask connection and x402 payment signing.
 * Exposed as window.WalletManager for use by the payment page.
 */
class WalletManager {
  constructor() {
    this.walletClient = null;
    this.account = null;
    this.onDisconnect = null;
  }

  /** Check if MetaMask is available */
  isAvailable() {
    return typeof window.ethereum !== "undefined";
  }

  /** Connect to MetaMask, returns address */
  async connect() {
    if (!this.isAvailable()) {
      throw new Error("MetaMask is not installed");
    }

    const [address] = await window.ethereum.request({
      method: "eth_requestAccounts",
    });

    this.account = address;
    this.walletClient = createWalletClient({
      account: address,
      transport: custom(window.ethereum),
    });

    // Listen for account changes
    window.ethereum.on("accountsChanged", (accounts) => {
      if (accounts.length === 0) {
        this.account = null;
        this.walletClient = null;
        if (this.onDisconnect) this.onDisconnect();
      } else {
        this.account = accounts[0];
        this.walletClient = createWalletClient({
          account: accounts[0],
          transport: custom(window.ethereum),
        });
      }
    });

    return address;
  }

  /** Extract chain ID from x402 payment requirements */
  _getChainId(payload) {
    const accepts = payload.accepts || [];
    if (accepts.length === 0) return null;
    const network = accepts[0].network;
    if (!network) return null;
    if (network.includes(":")) {
      return parseInt(network.split(":")[1], 10);
    }
    return NETWORK_NAME_MAP[network] || null;
  }

  /** Switch MetaMask to the correct chain */
  async _ensureCorrectChain(chainId) {
    const currentChainId = await window.ethereum.request({
      method: "eth_chainId",
    });
    const currentDecimal = parseInt(currentChainId, 16);

    if (currentDecimal !== chainId) {
      const hexChainId = "0x" + chainId.toString(16);
      await window.ethereum.request({
        method: "wallet_switchEthereumChain",
        params: [{ chainId: hexChainId }],
      });

      const chain = CHAIN_MAP[chainId];
      if (chain) {
        this.walletClient = createWalletClient({
          account: this.account,
          chain: chain,
          transport: custom(window.ethereum),
        });
      }
    }
  }

  /**
   * Sign an x402 payment given the payload from the 402 response.
   * Returns the base64-encoded payment header string.
   */
  async signPayment(payload) {
    if (!this.walletClient || !this.account) {
      throw new Error("Wallet not connected");
    }

    const chainId = this._getChainId(payload);
    if (chainId) {
      await this._ensureCorrectChain(chainId);
    }

    const signer = toClientEvmSigner({
      address: this.account,
      signTypedData: (params) => this.walletClient.signTypedData(params),
    });

    const client = new x402Client();
    registerExactEvmScheme(client, { signer });

    const paymentPayload = await client.createPaymentPayload(payload);
    const headerValue = encodePaymentSignatureHeader(paymentPayload);

    return headerValue;
  }
}

window.WalletManager = new WalletManager();
