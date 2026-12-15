package banking.simulator.remote.domain;

import ai.astraform.remote.domain.sdk.RemoteDomainProtocol;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

@Component
public class BankingProviderRevisionFilter extends OncePerRequestFilter {
    static final String EXPECTED_PROVIDER_REVISION_HEADER = "X-Astraform-Expected-Provider-Revision";

    @Override
    protected void doFilterInternal(
            HttpServletRequest request,
            HttpServletResponse response,
            FilterChain filterChain) throws ServletException, IOException {
        String expectedRevision = request.getHeader(EXPECTED_PROVIDER_REVISION_HEADER);
        if (expectedRevision != null
                || request.getRequestURI().equals(request.getContextPath() + RemoteDomainProtocol.MANIFEST_PATH)) {
            String revision = BankingRemoteDomainService.NATIVE_PROVIDER_REVISION;
            response.setHeader("X-Astraform-Provider-Revision", revision);
            if (expectedRevision != null && !revision.equals(expectedRevision)) {
                response.sendError(HttpServletResponse.SC_PRECONDITION_FAILED,
                        "Remote-domain provider revision does not match the pinned native contract");
                return;
            }
        }
        filterChain.doFilter(request, response);
    }
}
