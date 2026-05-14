package {{packageName}};

import io.restassured.http.ContentType;
import io.restassured.response.Response;
import io.restassured.specification.RequestSpecification;
import org.testng.annotations.AfterMethod;
import org.testng.annotations.BeforeClass;
import org.testng.annotations.Test;

import static io.restassured.RestAssured.given;
import static org.hamcrest.Matchers.notNullValue;

/**
 * Template for adapting generated scenarios to the local captain-app-automation framework.
 *
 * Replace placeholder setup with existing TokenUtil, DBUtil, RequestBuilder, base test,
 * listeners, and assertion helpers before committing executable tests.
 */
public class {{className}} {

    @BeforeClass(alwaysRun = true)
    public void setUpTestData() {
        // Use DBUtil or framework SQL helpers to create deterministic records.
    }

    @AfterMethod(alwaysRun = true)
    public void cleanUpTestData() {
        // Remove or reset records created by each test.
    }

    @Test(groups = {"e2e", "regression"})
    public void shouldValidateBusinessFlow() {
        Response response = authorizedRequest()
                .body(validRequestBody())
                .when()
                .post("{{endpointPath}}");

        response.then()
                .statusCode(200)
                .body(notNullValue());
    }

    private RequestSpecification authorizedRequest() {
        return given()
                .baseUri(System.getProperty("base.uri"))
                .contentType(ContentType.JSON)
                .header("Authorization", "Bearer " + System.getProperty("auth.token"));
    }

    private Object validRequestBody() {
        // Prefer RequestBuilder or existing payload factory classes.
        return new Object();
    }
}
